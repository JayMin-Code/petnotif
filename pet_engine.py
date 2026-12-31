"""
Play Mode physics, multi-screen boundary awareness, and animation state machine
for the Nyanko-sensei Desktop Pet.

Kept framework-agnostic (pure Python + dataclasses) so all behavior can be tested
independently of PyQt6 as well as driven cleanly at ~60 Hz by DesktopPet.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass(frozen=True)
class ScreenBounds:
    """Virtual-desktop screen geometry and usable (taskbar-excluded) bounds."""

    index: int
    x: int
    y: int
    width: int
    height: int
    avail_x: int
    avail_y: int
    avail_width: int
    avail_height: int

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.height

    @property
    def avail_right(self) -> int:
        return self.avail_x + self.avail_width

    @property
    def avail_bottom(self) -> int:
        return self.avail_y + self.avail_height

    @property
    def center_x(self) -> float:
        return self.x + self.width / 2.0

    @property
    def ground_y(self) -> float:
        """Floor baseline (top of taskbar / bottom of usable desktop area)."""
        return float(self.avail_bottom)

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px < self.right and self.y <= py < self.bottom

    def distance_sq_to(self, px: float, py: float) -> float:
        cx = min(max(px, float(self.x)), float(self.right - 1))
        cy = min(max(py, float(self.y)), float(self.bottom - 1))
        return (px - cx) ** 2 + (py - cy) ** 2


def find_screen_index(px: float, py: float, screens: List[ScreenBounds]) -> int:
    """Return index of the screen containing (px, py), or the nearest screen."""
    if not screens:
        return 0
    for i, scr in enumerate(screens):
        if scr.contains(px, py):
            return i
    best_i = 0
    best_d = screens[0].distance_sq_to(px, py)
    for i, scr in enumerate(screens[1:], start=1):
        d = scr.distance_sq_to(px, py)
        if d < best_d:
            best_d = d
            best_i = i
    return best_i


class PlayModeEngine:
    """
    Controls Nyanko-sensei's screen awareness, cursor chasing, jumping,
    multi-monitor boundary crossing, and 20s-chase -> stretch -> 3s-sit cycle.
    """

    CHASE_DURATION_MS = 20_000
    SIT_REST_DURATION_MS = 3_000
    STRETCH_DURATION_MS = 1_500
    JUMP_COOLDOWN_MS = 360
    LANDING_RECOVERY_MS = 140

    GRAVITY = 1650.0  # px / s^2
    WALK_SPEED = 145.0  # px / s
    RUN_SPEED = 330.0  # px / s

    def __init__(self, pet_size: int = 200, ground_offset_in_sprite: int = 158) -> None:
        self.pet_size = pet_size
        self.ground_offset_in_sprite = ground_offset_in_sprite

        # Scale-aware reach & collision distances (matched to 200x200 Nyanko-sensei)
        scale_f = pet_size / 200.0
        self.body_half_w = 48.0 * scale_f
        self.normal_reach = 135.0 * scale_f
        self.max_jump_reach = 360.0 * scale_f
        self.catch_enter_dx = 44.0 * scale_f
        self.catch_exit_dx = 60.0 * scale_f
        self.run_enter_dx = 215.0 * scale_f
        self.run_exit_dx = 160.0 * scale_f
        self.jump_trigger_dx = 155.0 * scale_f
        self.boundary_margin = self.body_half_w + 6.0

        # Foot-anchor coordinates in virtual desktop pixels
        self.x: float = 200.0
        self.y: float = 600.0
        self.vx: float = 0.0
        self.vy: float = 0.0
        self.facing: int = 1  # +1 right, -1 left

        self.grounded: bool = True
        self.is_dragging: bool = False
        self.current_screen_idx: int = 0
        self.crossing_dest_idx: Optional[int] = None

        # Animation state ("idle_blink", "walk", "run", "sit", "jump", "play_paws", "stretch", "hang")
        self.state: str = "idle_blink"

        # Timers
        self.cycle_phase: str = "CHASE"  # "CHASE" | "STRETCH" | "SIT_REST"
        self.play_active_ms: int = 0
        self.stretch_elapsed_ms: int = 0
        self.sit_rest_ms: int = 0
        self.jump_cooldown_ms: int = 0
        self.landing_ms: int = 0

    def update_pet_size(self, pet_size: int, ground_offset_in_sprite: int) -> None:
        self.pet_size = pet_size
        self.ground_offset_in_sprite = ground_offset_in_sprite
        scale_f = pet_size / 200.0
        self.body_half_w = 48.0 * scale_f
        self.normal_reach = 135.0 * scale_f
        self.max_jump_reach = 360.0 * scale_f
        self.catch_enter_dx = 44.0 * scale_f
        self.catch_exit_dx = 60.0 * scale_f
        self.run_enter_dx = 215.0 * scale_f
        self.run_exit_dx = 160.0 * scale_f
        self.jump_trigger_dx = 155.0 * scale_f
        self.boundary_margin = self.body_half_w + 6.0

    def set_window_top_left(self, wx: float, wy: float) -> None:
        self.x = wx + self.pet_size / 2.0
        self.y = wy + self.ground_offset_in_sprite

    def get_window_top_left(self) -> Tuple[int, int]:
        return (
            int(round(self.x - self.pet_size / 2.0)),
            int(round(self.y - self.ground_offset_in_sprite)),
        )

    def reset_cycle(self) -> None:
        self.cycle_phase = "CHASE"
        self.play_active_ms = 0
        self.stretch_elapsed_ms = 0
        self.sit_rest_ms = 0
        self.landing_ms = 0

    def start_drag(self) -> None:
        self.is_dragging = True
        self.vx = 0.0
        self.vy = 0.0
        self.grounded = False
        self.crossing_dest_idx = None
        self.state = "hang"

    def end_drag(self, screens: List[ScreenBounds], play_mode: bool = True) -> None:
        self.is_dragging = False
        self.current_screen_idx = find_screen_index(self.x, self.y, screens)
        scr = screens[self.current_screen_idx]
        self.x = min(max(self.x, scr.avail_x + self.body_half_w), scr.avail_right - self.body_half_w)
        if not play_mode:
            # In non-play/quiet mode, keep the user's chosen desktop placement
            self.y = min(max(self.y, float(scr.avail_y + self.ground_offset_in_sprite)), scr.ground_y)
            self.grounded = True
            self.vy = 0.0
            self.state = "idle_blink"
        elif self.y >= scr.ground_y - 2.0:
            self.y = scr.ground_y
            self.grounded = True
            self.vy = 0.0
            self.state = "idle_blink"
        else:
            self.grounded = False
            self.vy = 0.0
            self.state = "jump"

    def jump_frame_index(self, total_frames: int = 8) -> int:
        """Map vertical velocity & landing state cleanly to jump sprite frames (8-frame sheet)."""
        if total_frames <= 1:
            return 0
        if self.landing_ms > 0:
            raw_idx = 6 if self.landing_ms > self.LANDING_RECOVERY_MS * 0.45 else 7
        elif self.vy < -400.0:
            raw_idx = 1
        elif self.vy < -150.0:
            raw_idx = 2
        elif self.vy < 40.0:
            raw_idx = 3
        elif self.vy < 200.0:
            raw_idx = 4
        else:
            raw_idx = 5

        if total_frames == 8:
            return raw_idx
        return min(total_frames - 1, int(round(raw_idx * (total_frames - 1) / 7.0)))

    def stretch_frame_index(self, total_frames: int = 16) -> int:
        progress = min(0.999, max(0.0, self.stretch_elapsed_ms / max(1, self.STRETCH_DURATION_MS)))
        return int(progress * total_frames)

    def _find_adjacent_screen_in_direction(
        self, cur_scr: ScreenBounds, target_scr: ScreenBounds, screens: List[ScreenBounds], dir_x: int
    ) -> int:
        """Find the immediate neighboring screen along dir_x toward target_scr."""
        best_idx = target_scr.index
        best_dist = abs(target_scr.center_x - cur_scr.center_x)
        for idx, scr in enumerate(screens):
            if idx == cur_scr.index:
                continue
            if dir_x > 0 and scr.x >= cur_scr.right - 24:
                dist = scr.x - cur_scr.right
                if dist < best_dist:
                    best_dist = dist
                    best_idx = idx
            elif dir_x < 0 and scr.right <= cur_scr.x + 24:
                dist = cur_scr.x - scr.right
                if dist < best_dist:
                    best_dist = dist
                    best_idx = idx
        return best_idx

    def _trigger_boundary_jump(self, cur_scr: ScreenBounds, dest_scr: ScreenBounds, dir_x: int) -> None:
        self.grounded = False
        self.crossing_dest_idx = dest_scr.index
        self.facing = dir_x
        self.state = "jump"
        self.jump_cooldown_ms = self.JUMP_COOLDOWN_MS

        # Arc high enough to clear the higher of the two screen floors smoothly
        highest_ground = min(cur_scr.ground_y, dest_scr.ground_y)
        peak_y = highest_ground - min(135.0, max(95.0, self.normal_reach * 0.85))
        rise = max(85.0, self.y - peak_y)
        self.vy = -math.sqrt(2.0 * self.GRAVITY * rise)

        # Solve flight time from cur_scr ground to dest_scr ground so vx lands cleanly inside dest_scr
        t_up = -self.vy / self.GRAVITY
        drop = max(20.0, dest_scr.ground_y - peak_y)
        t_down = math.sqrt(2.0 * drop / self.GRAVITY)
        total_t = max(0.35, t_up + t_down)

        landing_x = (
            dest_scr.avail_x + self.body_half_w + 42.0
            if dir_x > 0
            else dest_scr.avail_right - self.body_half_w - 42.0
        )
        self.vx = (landing_x - self.x) / total_t

    def _trigger_catch_jump(self, cursor_x: float, cursor_y: float, ground_y: float) -> None:
        self.grounded = False
        self.crossing_dest_idx = None
        self.state = "jump"
        self.jump_cooldown_ms = self.JUMP_COOLDOWN_MS

        desired_height = min(self.max_jump_reach + 10.0, max(self.normal_reach + 20.0, ground_y - cursor_y + 28.0))
        self.vy = -math.sqrt(2.0 * self.GRAVITY * desired_height)

        t_up = -self.vy / self.GRAVITY
        dx = cursor_x - self.x
        if abs(dx) > 6.0:
            self.facing = 1 if dx > 0 else -1
        # Reach cursor_x around apex/descent
        self.vx = max(-360.0, min(360.0, dx / max(0.25, t_up * 1.15)))

    def _step_airborne(self, dt_sec: float, screens: List[ScreenBounds]) -> None:
        self.x += self.vx * dt_sec
        self.vy += self.GRAVITY * dt_sec
        self.y += self.vy * dt_sec

        # Determine active floor during flight (supports cross-screen jump!)
        if self.crossing_dest_idx is not None and 0 <= self.crossing_dest_idx < len(screens):
            dest_scr = screens[self.crossing_dest_idx]
            if self.current_screen_idx == dest_scr.index:
                active_scr = dest_scr
            else:
                cur_scr = screens[self.current_screen_idx]
                crossed = (
                    (self.facing > 0 and self.x >= cur_scr.right - 2.0)
                    or (self.facing < 0 and self.x <= cur_scr.x + 2.0)
                    or dest_scr.contains(self.x, dest_scr.ground_y - 10.0)
                )
                if crossed:
                    self.current_screen_idx = dest_scr.index
                    active_scr = dest_scr
                else:
                    active_scr = cur_scr
        else:
            self.current_screen_idx = find_screen_index(self.x, self.y, screens)
            active_scr = screens[self.current_screen_idx]
            # Keep single-screen jumps inside screen horizontal limits
            self.x = min(
                max(self.x, active_scr.avail_x + self.body_half_w),
                active_scr.avail_right - self.body_half_w,
            )

        floor_y = active_scr.ground_y
        if self.y >= floor_y and self.vy >= 0.0:
            self.y = floor_y
            self.vy = 0.0
            self.vx = 0.0
            self.grounded = True
            self.crossing_dest_idx = None
            self.landing_ms = self.LANDING_RECOVERY_MS
            self.jump_cooldown_ms = self.JUMP_COOLDOWN_MS
            self.current_screen_idx = active_scr.index
            self.x = min(
                max(self.x, active_scr.avail_x + self.body_half_w),
                active_scr.avail_right - self.body_half_w,
            )
            self.state = "jump"
        else:
            self.state = "jump"

    def step(
        self,
        dt_ms: int,
        cursor_x: float,
        cursor_y: float,
        screens: List[ScreenBounds],
        play_mode: bool = True,
    ) -> str:
        """Advance physics and state machine by dt_ms; returns active animation name."""
        if not screens:
            return self.state

        if self.is_dragging:
            self.state = "hang"
            return self.state

        dt_ms = max(1, min(dt_ms, 100))
        dt_sec = dt_ms / 1000.0

        if self.jump_cooldown_ms > 0:
            self.jump_cooldown_ms = max(0, self.jump_cooldown_ms - dt_ms)
        if self.landing_ms > 0:
            self.landing_ms = max(0, self.landing_ms - dt_ms)

        # Keep screen index valid
        if self.current_screen_idx >= len(screens):
            self.current_screen_idx = find_screen_index(self.x, self.y, screens)

        # If airborne, finish arc/fall smoothly before rest/state transitions
        if not self.grounded:
            if play_mode and self.cycle_phase == "CHASE":
                self.play_active_ms += dt_ms
            self._step_airborne(dt_sec, screens)
            return self.state

        # Snap gently to ground if current screen shifted (or first entry into play mode)
        self.current_screen_idx = find_screen_index(self.x, self.y, screens)
        pet_scr = screens[self.current_screen_idx]
        if play_mode and abs(self.y - pet_scr.ground_y) > 2.0:
            # Fall onto ground if spawned/toggled while floating above taskbar
            if self.y < pet_scr.ground_y:
                self.grounded = False
                self.vy = 0.0
                self._step_airborne(dt_sec, screens)
                return self.state
            self.y = pet_scr.ground_y

        if not play_mode:
            self.vx = 0.0
            self.state = "idle_blink"
            return self.state

        # ------------------------------------------------------------------
        # Feature 4 & 5: 20s active chase -> Stretch -> 3s Sit -> Resume
        # ------------------------------------------------------------------
        if self.cycle_phase == "STRETCH":
            self.vx = 0.0
            self.state = "stretch"
            self.stretch_elapsed_ms += dt_ms
            if self.stretch_elapsed_ms >= self.STRETCH_DURATION_MS:
                self.cycle_phase = "SIT_REST"
                self.sit_rest_ms = 0
                self.state = "sit"
            return self.state

        if self.cycle_phase == "SIT_REST":
            self.vx = 0.0
            self.state = "sit"
            self.sit_rest_ms += dt_ms
            if self.sit_rest_ms >= self.SIT_REST_DURATION_MS:
                self.reset_cycle()
            else:
                return self.state

        # Brief landing squash frame right after touchdown
        if self.landing_ms > 0:
            self.vx = 0.0
            self.state = "jump"
            return self.state

        # Check if 20 seconds of chasing/playing elapsed while grounded
        if self.play_active_ms >= self.CHASE_DURATION_MS:
            self.vx = 0.0
            self.cycle_phase = "STRETCH"
            self.stretch_elapsed_ms = 0
            self.state = "stretch"
            return self.state

        # ------------------------------------------------------------------
        # Feature 1, 2, 3, 6: Screen-aware cursor evaluation
        # ------------------------------------------------------------------
        cur_idx = find_screen_index(cursor_x, cursor_y, screens)
        cur_scr = screens[cur_idx]

        # Check if cursor is on another screen (extended display!)
        if cur_idx != self.current_screen_idx:
            # Determine if destination screen lies left or right of pet_scr
            dir_x = 0
            if cur_scr.x >= pet_scr.right - 24 or cur_scr.center_x > pet_scr.center_x + 40:
                dir_x = 1
            elif cur_scr.right <= pet_scr.x + 24 or cur_scr.center_x < pet_scr.center_x - 40:
                dir_x = -1

            if dir_x != 0:
                dest_idx = self._find_adjacent_screen_in_direction(pet_scr, cur_scr, screens, dir_x)
                dest_scr = screens[dest_idx]

                # Check vertical reachability on target screen (Feature 6)
                target_h_above_ground = cur_scr.ground_y - cursor_y
                if target_h_above_ground > self.max_jump_reach:
                    self.vx = 0.0
                    self.facing = dir_x
                    self.state = "idle_blink"
                    return self.state

                # Cursor on extended display is reachable! Run to screen boundary and jump across.
                self.play_active_ms += dt_ms
                edge_x = (
                    pet_scr.avail_right - self.boundary_margin
                    if dir_x > 0
                    else pet_scr.avail_x + self.boundary_margin
                )
                dist_to_edge = abs(edge_x - self.x)
                self.facing = dir_x

                if dist_to_edge <= 12.0 and self.jump_cooldown_ms <= 0:
                    self._trigger_boundary_jump(pet_scr, dest_scr, dir_x)
                    return self.state

                # Move toward the screen boundary
                if self.state == "run":
                    speed = self.RUN_SPEED if dist_to_edge > self.run_exit_dx else self.WALK_SPEED
                    self.state = "run" if dist_to_edge > self.run_exit_dx else "walk"
                else:
                    use_run = dist_to_edge > self.run_enter_dx
                    speed = self.RUN_SPEED if use_run else self.WALK_SPEED
                    self.state = "run" if use_run else "walk"

                step_dx = min(dist_to_edge, speed * dt_sec)
                self.x += dir_x * step_dx
                self.vx = dir_x * speed
                return self.state

        # Same screen (or vertically stacked display fallback)
        height_above_ground = pet_scr.ground_y - cursor_y
        dx = cursor_x - self.x
        abs_dx = abs(dx)

        # Feature 6: Cursor out of reach vertically -> sit Idle and blink
        if height_above_ground > self.max_jump_reach:
            self.vx = 0.0
            if abs_dx > 14.0:
                self.facing = 1 if dx > 0 else -1
            self.state = "idle_blink"
            return self.state

        # Cursor is within reachable vertical range (active chase!)
        self.play_active_ms += dt_ms

        # Feature 3: Only jump when cursor is higher than his normal reach
        if height_above_ground > self.normal_reach:
            if abs_dx > self.jump_trigger_dx:
                # Approach horizontally first before leaping
                self.facing = 1 if dx > 0 else -1
                use_run = (abs_dx > self.run_enter_dx) or (self.state == "run" and abs_dx > self.run_exit_dx)
                speed = self.RUN_SPEED if use_run else self.WALK_SPEED
                self.state = "run" if use_run else "walk"
                self.x += self.facing * min(abs_dx, speed * dt_sec)
                self.x = min(
                    max(self.x, pet_scr.avail_x + self.body_half_w),
                    pet_scr.avail_right - self.body_half_w,
                )
                self.vx = self.facing * speed
                return self.state

            if self.jump_cooldown_ms <= 0:
                self._trigger_catch_jump(cursor_x, cursor_y, pet_scr.ground_y)
                return self.state

            # Brief crouch/idle while waiting on jump cooldown
            self.vx = 0.0
            if abs_dx > 10.0:
                self.facing = 1 if dx > 0 else -1
            self.state = "idle_blink"
            return self.state

        # Within normal vertical reach: follow horizontally or play with paws if caught!
        in_catch_zone = (
            abs_dx <= self.catch_exit_dx
            if self.state == "play_paws"
            else abs_dx <= self.catch_enter_dx
        )
        if in_catch_zone:
            self.vx = 0.0
            if abs_dx > 8.0:
                self.facing = 1 if dx > 0 else -1
            self.state = "play_paws"
            return self.state

        self.facing = 1 if dx > 0 else -1
        use_run = (abs_dx > self.run_enter_dx) or (self.state == "run" and abs_dx > self.run_exit_dx)
        speed = self.RUN_SPEED if use_run else self.WALK_SPEED
        self.state = "run" if use_run else "walk"

        move_amt = min(abs_dx, speed * dt_sec)
        self.x += self.facing * move_amt
        self.x = min(
            max(self.x, pet_scr.avail_x + self.body_half_w),
            pet_scr.avail_right - self.body_half_w,
        )
        self.vx = self.facing * speed
        return self.state
