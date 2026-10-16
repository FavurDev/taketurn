"""Renderer plus static window: programmatic 700x800 board frame, no asset loads."""

# CHANGELOG:
# - Sprint 1: Created renderer plus static window module (tile styling, frame painter, static entry).
# - Phase 4 Sprint 1: Merge feedback plus HUD band (draw_flash, draw_particles, draw_hud; programmatic drawing only).

from __future__ import annotations

import sys

from src.game import palette


def resolve_tile_style(value: int) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """Map a cell value to (fill color, text color).

    Args:
        value: Cell value (0 means empty).

    Returns:
        Tuple of fill color and numeral text color.
    """
    fills = {
        0: palette.EMPTY_CELL,
        2: palette.TILE_2,
        4: palette.TILE_4,
        8: palette.TILE_8,
        16: palette.TILE_16,
        32: palette.TILE_32,
        64: palette.TILE_64,
        128: palette.TILE_128,
        256: palette.TILE_256,
        512: palette.TILE_512,
        1024: palette.TILE_1024,
    }
    fill = fills.get(value, palette.TILE_2048)
    text = palette.TEXT_DARK if value in (0, 2, 4) else palette.TEXT_LIGHT
    return fill, text


class Renderer:
    """Paint full frames from snapshot data with cached resources."""

    def __init__(self, screen) -> None:
        """Cache the display Surface, font objects, and layout metrics once.

        Args:
            screen: Display Surface the renderer paints each frame onto.
        """
        import pygame

        self._screen = screen
        self._origin_x = palette.GRID_ORIGIN_X
        self._origin_y = palette.GRID_ORIGIN_Y
        self._tile_size = palette.TILE_SIZE
        self._gutter = palette.GUTTER
        self._cols = palette.GRID_COLS
        self._rows = palette.GRID_ROWS
        tile_size = max(12, palette.TILE_SIZE // 3)
        self._tile_font = pygame.font.SysFont(None, tile_size)
        self._score_font = pygame.font.SysFont(None, 28)
        self._veil = self._build_veil()
        self._hovered: str | None = None
        self._pressed: str | None = None

    def _build_veil(self):
        """Build the cached game-over veil surface once."""
        import pygame

        try:
            veil = pygame.Surface(
                (palette.WINDOW_WIDTH, palette.WINDOW_HEIGHT), pygame.SRCALPHA
            )
            veil.fill((*palette.GRID_BACKGROUND, 160))
            return veil
        except pygame.error as exc:
            sys.stderr.write(f"favur2048: veil build failed ({exc}); veil disabled\n")
            return None

    def get_button_rects(self):
        """Return Undo/Restart/Exit rects in the header band above the grid.

        Returns:
            Dict keyed by undo, restart, exit with each side at least 44 units.
        """
        import pygame

        band_y = 8
        band_h = 44
        total = palette.WINDOW_WIDTH
        margin = 20
        gap = 15
        width = (total - margin * 2 - gap * 2) // 3
        rects = {
            "undo": pygame.Rect(margin, band_y, width, band_h),
            "restart": pygame.Rect(margin + width + gap, band_y, width, band_h),
            "exit": pygame.Rect(margin + (width + gap) * 2, band_y, width, band_h),
        }
        return rects

    def hit_test_button(self, pos):
        """Map a mouse position to a button name without ever raising.

        Args:
            pos: (x, y) pair to test.

        Returns:
            'undo', 'restart', 'exit', or None.
        """
        import pygame

        try:
            if not isinstance(pos, (list, tuple)) or len(pos) != 2:
                return None
            x, y = pos
            if isinstance(x, bool) or isinstance(y, bool):
                return None
            if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
                return None
            rects = self.get_button_rects()
            if rects["undo"].collidepoint(int(x), int(y)):
                return "undo"
            if rects["restart"].collidepoint(int(x), int(y)):
                return "restart"
            if rects["exit"].collidepoint(int(x), int(y)):
                return "exit"
            return None
        except (AttributeError, OverflowError, TypeError, ValueError, pygame.error) as exc:
            sys.stderr.write(f"favur2048: button hit-test failed ({exc}); reporting None\n")
            return None

    def get_play_again_rect(self):
        """Return Play Again rect painted by draw_game_over.

        Returns:
            Rect at (cx-110, cy+48, 220, 48) from palette window center.
        """
        import pygame

        cx = palette.WINDOW_WIDTH // 2
        cy = palette.WINDOW_HEIGHT // 2
        return pygame.Rect(cx - 110, cy + 48, 220, 48)

    def hit_test_play_again(self, pos) -> bool:
        """True when pos lies inside get_play_again_rect(); False otherwise, never raises.

        Args:
            pos: (x, y) pair to test.

        Returns:
            True inside the rect, False otherwise.
        """
        import pygame

        try:
            rect = self.get_play_again_rect()
            if rect is None:
                return False
            if not isinstance(pos, (list, tuple)) or len(pos) != 2:
                return False
            x, y = pos
            if isinstance(x, bool) or isinstance(y, bool):
                return False
            if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
                return False
            return bool(rect.collidepoint(int(x), int(y)))
        except (AttributeError, OverflowError, TypeError, ValueError, pygame.error) as exc:
            sys.stderr.write(f"favur2048: play-again hit-test failed ({exc}); reporting False\n")
            return False

    def draw_frame(
        self, board_snapshot: list[list[int]], score_value: int, high_score: int
    ) -> None:
        """Paint background, grid, tiles, numerals, buttons, HUD cards, then flip once.

        Also paints Undo/Restart/Exit button rects plus Score/Best cards,
        the preview swatch placeholder, and the persistent hints footer
        via the shared HUD paint helper.

        Args:
            board_snapshot: 4-by-4 list of ints treated as read-only (0 means empty).
            score_value: Live session score rendered in the Score card.
            high_score: Persisted best score rendered in the Best card.

        Malformed snapshot shapes render nothing rather than raising.
        """
        import pygame

        if not isinstance(board_snapshot, list) or len(board_snapshot) != palette.GRID_ROWS:
            return
        for row in board_snapshot:
            if not isinstance(row, list) or len(row) != palette.GRID_COLS:
                return
        self._screen.fill(palette.BACKGROUND)
        width = self._cols * self._tile_size + (self._cols - 1) * self._gutter
        height = self._rows * self._tile_size + (self._rows - 1) * self._gutter
        panel = pygame.Rect(
            self._origin_x - self._gutter,
            self._origin_y - self._gutter,
            width + self._gutter * 2,
            height + self._gutter * 2,
        )
        self._screen.fill(palette.GRID_BACKGROUND, panel)
        for r in range(palette.GRID_ROWS):
            for c in range(palette.GRID_COLS):
                x = self._origin_x + c * (self._tile_size + self._gutter)
                y = self._origin_y + r * (self._tile_size + self._gutter)
                rect = pygame.Rect(x, y, self._tile_size, self._tile_size)
                value = board_snapshot[r][c]
                fill, text_color = resolve_tile_style(value)
                self._screen.fill(fill, rect)
                if value != 0:
                    numeral = self._tile_font.render(str(value), True, text_color)
                    pos = numeral.get_rect(center=rect.center)
                    self._screen.blit(numeral, pos)
        try:
            rects = self.get_button_rects()
            labels = {"undo": "Undo", "restart": "Restart", "exit": "Exit"}
            for key, rect in rects.items():
                if key == self._pressed:
                    fill = palette.GRID_BACKGROUND
                    border = palette.TEXT_DARK
                    label_color = palette.TEXT_LIGHT
                    width = 4
                elif key == self._hovered:
                    fill = palette.TILE_4
                    border = palette.TEXT_DARK
                    label_color = palette.TEXT_DARK
                    width = 4
                else:
                    fill = palette.TILE_2
                    border = palette.GRID_BACKGROUND
                    label_color = palette.TEXT_DARK
                    width = 2
                self._screen.fill(fill, rect)
                pygame.draw.rect(self._screen, border, rect, width)
                label = self._score_font.render(labels[key], True, label_color)
                self._screen.blit(label, label.get_rect(center=rect.center))
        except (AttributeError, TypeError, ValueError, pygame.error) as exc:
            sys.stderr.write(f"favur2048: button label paint failed ({exc}); continuing frame\n")
        try:
            self._paint_hud(score_value, high_score, "", None)
        except (AttributeError, TypeError, ValueError, pygame.error) as exc:
            sys.stderr.write(f"favur2048: HUD repaint failed ({exc}); continuing frame\n")
        pygame.display.flip()

    def _paint_hud(self, score_value, high_score, identity, peek) -> None:
        """Paint Score/Best cards, preview swatch, identity line, footer."""
        import pygame

        if isinstance(score_value, bool) or not isinstance(score_value, int):
            score_value = 0
        if isinstance(high_score, bool) or not isinstance(high_score, int):
            high_score = 0
        if not isinstance(identity, str):
            identity = ""
        score_card = pygame.Rect(self._origin_x, 58, 200, 54)
        best_card = pygame.Rect(self._origin_x + 220, 58, 200, 54)
        slot = pygame.Rect(self._origin_x + 440, 58, 200, 54)
        for card in (score_card, best_card):
            self._screen.fill(palette.EMPTY_CELL, card)
            pygame.draw.rect(self._screen, palette.GRID_BACKGROUND, card, 2)
        score_label = self._score_font.render("SCORE", True, palette.TEXT_DARK)
        self._screen.blit(score_label, (score_card.x + 8, score_card.y + 4))
        score_val = self._score_font.render(str(score_value), True, palette.TEXT_DARK)
        self._screen.blit(score_val, (score_card.x + 8, score_card.y + 22))
        best_label = self._score_font.render("BEST", True, palette.TEXT_DARK)
        self._screen.blit(best_label, (best_card.x + 8, best_card.y + 4))
        best_val = self._score_font.render(str(high_score), True, palette.TEXT_DARK)
        self._screen.blit(best_val, (best_card.x + 8, best_card.y + 22))
        valid_peek = False
        value = 0
        if isinstance(peek, (list, tuple)) and len(peek) == 3:
            value, row, col = peek
            if (
                not isinstance(row, bool)
                and not isinstance(col, bool)
                and isinstance(row, int)
                and isinstance(col, int)
                and 0 <= row < palette.GRID_ROWS
                and 0 <= col < palette.GRID_COLS
                and not isinstance(value, bool)
                and isinstance(value, int)
            ):
                valid_peek = True
        if valid_peek:
            fill, _text = resolve_tile_style(value)
            self._screen.fill(fill, slot)
            pygame.draw.rect(self._screen, palette.GRID_BACKGROUND, slot, 2)
            numeral = self._score_font.render(str(value), True, palette.TEXT_DARK)
            self._screen.blit(numeral, numeral.get_rect(center=slot.center))
        else:
            pygame.draw.rect(self._screen, palette.GRID_BACKGROUND, slot, 2)
            label = self._score_font.render("NEXT", True, palette.TEXT_DARK)
            self._screen.blit(label, label.get_rect(center=slot.center))
        if identity:
            ident_img = self._score_font.render(identity, True, palette.TEXT_DARK)
            self._screen.blit(ident_img, (slot.x, slot.y + slot.height + 2))
        footer = self._score_font.render(
            "Arrows move | U/Z undo | R restart | Esc quit | click buttons",
            True,
            palette.TEXT_DARK,
        )
        self._screen.blit(footer, (self._origin_x, palette.WINDOW_HEIGHT - 22))

    def draw_flash(self, merged_cells: list[tuple[int, int]], age_s: float, board_snapshot=None) -> None:
        """Paint a fading highlight rect over each merged cell, numeral kept legible.

        Args:
            merged_cells: List of (row, col) pairs in 0..3.
            age_s: Elapsed seconds since merge; fresh is brightest.
            board_snapshot: Optional 4-by-4 grid; when supplied, each merged
                numeral is re-rendered centered on top of the flash overlay.
        """
        import pygame

        if not isinstance(merged_cells, list) or not merged_cells:
            return
        if isinstance(age_s, bool) or not isinstance(age_s, (int, float)):
            return
        if age_s < 0:
            return
        duration = 0.5
        fade = 1.0 - float(age_s) / duration
        if fade <= 0:
            return
        base = palette.TILE_2048
        bright = (255, 255, 255)
        color = tuple(int(b + (w - b) * fade) for b, w in zip(base, bright))
        for entry in merged_cells:
            if not isinstance(entry, (list, tuple)) or len(entry) != 2:
                continue
            row, col = entry
            if isinstance(row, bool) or isinstance(col, bool):
                continue
            if not isinstance(row, int) or not isinstance(col, int):
                continue
            if not 0 <= row < palette.GRID_ROWS or not 0 <= col < palette.GRID_COLS:
                continue
            x = self._origin_x + col * (self._tile_size + self._gutter)
            y = self._origin_y + row * (self._tile_size + self._gutter)
            rect = pygame.Rect(x, y, self._tile_size, self._tile_size)
            pygame.draw.rect(self._screen, color, rect)
            try:
                if (
                    isinstance(board_snapshot, list)
                    and len(board_snapshot) == palette.GRID_ROWS
                    and isinstance(board_snapshot[row], list)
                    and len(board_snapshot[row]) == palette.GRID_COLS
                ):
                    cell_value = board_snapshot[row][col]
                    if (
                        not isinstance(cell_value, bool)
                        and isinstance(cell_value, int)
                        and cell_value != 0
                    ):
                        numeral = self._tile_font.render(
                            str(cell_value), True, palette.TEXT_DARK
                        )
                        self._screen.blit(numeral, numeral.get_rect(center=rect.center))
            except (AttributeError, TypeError, ValueError, pygame.error) as exc:
                sys.stderr.write(f"favur2048: tile numeral paint failed ({exc}); tile kept\n")

    def draw_particles(self, merged_cells: list[tuple[int, int]], age_s: float) -> None:
        """Paint a deterministic stateless rect burst per merged cell.

        Args:
            merged_cells: List of (row, col) pairs in 0..3.
            age_s: Elapsed seconds since merge; burst shrinks with age.
        """
        import pygame

        if not isinstance(merged_cells, list) or not merged_cells:
            return
        if isinstance(age_s, bool) or not isinstance(age_s, (int, float)):
            return
        if age_s < 0:
            return
        duration = 0.5
        scale = 1.0 - float(age_s) / duration
        if scale <= 0:
            return
        color = palette.TEXT_LIGHT
        for entry in merged_cells:
            if not isinstance(entry, (list, tuple)) or len(entry) != 2:
                continue
            row, col = entry
            if isinstance(row, bool) or isinstance(col, bool):
                continue
            if not isinstance(row, int) or not isinstance(col, int):
                continue
            if not 0 <= row < palette.GRID_ROWS or not 0 <= col < palette.GRID_COLS:
                continue
            x = self._origin_x + col * (self._tile_size + self._gutter)
            y = self._origin_y + row * (self._tile_size + self._gutter)
            cx = x + self._tile_size // 2
            cy = y + self._tile_size // 2
            size = max(2, int(10 * scale))
            for i in range(4):
                dx = ((row * 7 + col * 13 + i * 29) % 41) - 20
                dy = ((row * 11 + col * 5 + i * 17) % 41) - 20
                px = int(cx + dx * scale)
                py = int(cy + dy * scale)
                pygame.draw.rect(self._screen, color, pygame.Rect(px, py, size, size))

    def draw_hud(
        self,
        score_value: int,
        high_score: int,
        identity: str,
        peek: tuple | None = None,
    ) -> None:
        """Render Score/Best cards, live preview swatch, identity, footer.

        Args:
            score_value: Live session score; malformed values coerce to 0.
            high_score: Persisted best score; malformed values coerce to 0.
            identity: Twist identity string rendered verbatim.
            peek: Optional (value, row, col) triple for the live swatch.
        """
        self._paint_hud(score_value, high_score, identity, peek)

    def draw_toast(
        self,
        unlock_names: list[str],
        elapsed_s: float,
        registry: tuple | None = None,
    ) -> None:
        """Show the newest unlock as 'name — description' with 3-second fade.

        Args:
            unlock_names: Possibly-empty name list, newest last.
            elapsed_s: Seconds since latch, injected float.
            registry: Optional achievements roster for description lookup.
        """

        if not isinstance(unlock_names, list) or not unlock_names:
            return
        if isinstance(elapsed_s, bool) or not isinstance(elapsed_s, (int, float)):
            return
        if elapsed_s < 0:
            return
        fade = 1.0 - float(elapsed_s) / 3.0
        if fade <= 0:
            return
        newest = unlock_names[-1]
        if not isinstance(newest, str):
            newest = str(newest)
        if not newest:
            return
        description = ""
        try:
            roster = registry
            if roster is None:
                from src.game.achievements import ACHIEVEMENTS as _roster

                roster = _roster
            for entry in roster:
                name = getattr(entry, "name", None)
                if name == newest:
                    description = str(getattr(entry, "description", ""))
                    break
        except (AttributeError, TypeError, ValueError) as exc:
            sys.stderr.write(f"favur2048: toast description lookup failed ({exc}); using name only\n")
            description = ""
        line = f"{newest} \u2014 {description}" if description else newest
        text_img = self._score_font.render(line, True, palette.TEXT_LIGHT)
        band = self.get_toast_rect()
        self._screen.fill(palette.TEXT_DARK, band)
        self._screen.blit(text_img, text_img.get_rect(center=band.center))

    def set_button_state(self, hovered: str | None, pressed: str | None) -> None:
        """Track hover/press button names; coerce unknown names to None.

        Args:
            hovered: Button name under the pointer, or None when outside.
            pressed: Button name held down, or None when released.
        """
        valid = {"undo", "restart", "exit"}
        self._hovered = hovered if hovered in valid else None
        self._pressed = pressed if pressed in valid else None

    def get_toast_rect(self):
        """Return the non-occluding toast band rect above the grid area.

        Returns:
            Toast band rect Rect(20, 82, 660, 32) disjoint from every playable cell rect.
        """
        import pygame

        return pygame.Rect(20, 82, 660, 32)

    def draw_slide(self, pre_grid, post_grid, direction, age_s: float) -> None:
        """Interpolate sliding tiles from pre toward post cells by age.

        Args:
            pre_grid: 4-by-4 snapshot taken before the move.
            post_grid: 4-by-4 snapshot taken after the move.
            direction: Slide direction (up, down, left, or right).
            age_s: Elapsed seconds since the move; paints nothing past 0.12s.
        """
        import pygame

        if not isinstance(pre_grid, list) or not isinstance(post_grid, list):
            return
        if isinstance(age_s, bool) or not isinstance(age_s, (int, float)):
            return
        if age_s < 0:
            return
        duration = 0.12
        if age_s >= duration:
            return
        t = float(age_s) / duration
        step = self._tile_size + self._gutter
        vec = {"left": (0, -1), "right": (0, 1), "up": (-1, 0), "down": (1, 0)}.get(direction, (0, 0))
        for r in range(palette.GRID_ROWS):
            for c in range(palette.GRID_COLS):
                try:
                    v = pre_grid[r][c]
                except (AttributeError, IndexError, KeyError, TypeError) as exc:
                    sys.stderr.write(f"favur2048: slide cell lookup failed ({exc}); skipping cell\n")
                    continue
                if not isinstance(v, int) or isinstance(v, bool) or v == 0:
                    continue
                x = self._origin_x + c * step + vec[1] * step * t * 0.5
                y = self._origin_y + r * step + vec[0] * step * t * 0.5
                rect = pygame.Rect(int(x), int(y), self._tile_size, self._tile_size)
                fill, text_color = resolve_tile_style(v)
                self._screen.fill(fill, rect)
                numeral = self._tile_font.render(str(v), True, text_color)
                self._screen.blit(numeral, numeral.get_rect(center=rect.center))

    def draw_merge_pop(self, merged_cells, age_s: float, board_snapshot=None) -> None:
        """Scale merged rects with a pop curve; repaint numerals legibly.

        Args:
            merged_cells: List of (row, col) pairs in 0..3.
            age_s: Elapsed seconds since merge; paints nothing past 0.5s.
            board_snapshot: Optional 4-by-4 grid for numeral repaint.
        """
        import pygame

        if not isinstance(merged_cells, list) or not merged_cells:
            return
        if isinstance(age_s, bool) or not isinstance(age_s, (int, float)):
            return
        if age_s < 0 or age_s >= 0.5:
            return
        grow = 1.0 + 0.25 * (1.0 - float(age_s) / 0.5)
        for entry in merged_cells:
            if not isinstance(entry, (list, tuple)) or len(entry) != 2:
                continue
            row, col = entry
            if isinstance(row, bool) or isinstance(col, bool):
                continue
            if not isinstance(row, int) or not isinstance(col, int):
                continue
            if not 0 <= row < palette.GRID_ROWS or not 0 <= col < palette.GRID_COLS:
                continue
            x = self._origin_x + col * (self._tile_size + self._gutter)
            y = self._origin_y + row * (self._tile_size + self._gutter)
            cx, cy = x + self._tile_size // 2, y + self._tile_size // 2
            w = max(4, int(self._tile_size * grow))
            rect = pygame.Rect(cx - w // 2, cy - w // 2, w, w)
            pygame.draw.rect(self._screen, palette.TILE_2048, rect)
            try:
                if isinstance(board_snapshot, list) and len(board_snapshot) == palette.GRID_ROWS:
                    cell = board_snapshot[row][col]
                    if isinstance(cell, int) and not isinstance(cell, bool) and cell != 0:
                        numeral = self._tile_font.render(str(cell), True, palette.TEXT_DARK)
                        self._screen.blit(numeral, numeral.get_rect(center=rect.center))
            except (AttributeError, TypeError, ValueError, pygame.error) as exc:
                sys.stderr.write(f"favur2048: merge-pop numeral paint failed ({exc}); rect kept\n")

    def draw_score_popup(self, amount: int, merged_cells, age_s: float) -> None:
        """Float +N above the first merged cell with fade.

        Args:
            amount: Score delta to display; non-positive paints nothing.
            merged_cells: List of (row, col) pairs anchoring the popup.
            age_s: Elapsed seconds since merge; paints nothing past 0.8s.
        """
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            return
        if isinstance(age_s, bool) or not isinstance(age_s, (int, float)):
            return
        if age_s < 0 or age_s >= 0.8:
            return
        if not isinstance(merged_cells, list) or not merged_cells:
            return
        first = merged_cells[0]
        if not isinstance(first, (list, tuple)) or len(first) != 2:
            return
        row, col = first
        if isinstance(row, bool) or isinstance(col, bool):
            return
        if not isinstance(row, int) or not isinstance(col, int):
            return
        if not 0 <= row < palette.GRID_ROWS or not 0 <= col < palette.GRID_COLS:
            return
        import pygame

        x = self._origin_x + col * (self._tile_size + self._gutter) + self._tile_size // 2
        y = self._origin_y + row * (self._tile_size + self._gutter) - int(float(age_s) / 0.8 * 40)
        base_img = self._score_font.render(f"+{amount}", True, palette.TEXT_DARK)
        try:
            text_img = pygame.transform.scale2x(base_img)
        except pygame.error:
            text_img = base_img
        self._screen.blit(text_img, text_img.get_rect(center=(int(x), int(y))))

    def draw_spawn_in(self, peek, age_s: float) -> None:
        """Grow the newly spawned tile from small to full size.

        Args:
            peek: Preview tuple (value, row, col) or None.
            age_s: Elapsed seconds since spawn; paints nothing past 0.25s.
        """
        import pygame

        if peek is None:
            return
        if not isinstance(peek, (list, tuple)) or len(peek) != 3:
            return
        value, row, col = peek
        if isinstance(row, bool) or isinstance(col, bool):
            return
        if not isinstance(row, int) or not isinstance(col, int):
            return
        if not 0 <= row < palette.GRID_ROWS or not 0 <= col < palette.GRID_COLS:
            return
        if isinstance(value, bool) or not isinstance(value, int):
            return
        if isinstance(age_s, bool) or not isinstance(age_s, (int, float)):
            return
        if age_s < 0 or age_s >= 0.25:
            return
        frac = 0.4 + 0.6 * (float(age_s) / 0.25)
        w = max(4, int(self._tile_size * frac))
        x = self._origin_x + col * (self._tile_size + self._gutter)
        y = self._origin_y + row * (self._tile_size + self._gutter)
        cx, cy = x + self._tile_size // 2, y + self._tile_size // 2
        rect = pygame.Rect(cx - w // 2, cy - w // 2, w, w)
        fill, text_color = resolve_tile_style(value)
        self._screen.fill(fill, rect)
        numeral = self._score_font.render(str(value), True, text_color)
        self._screen.blit(numeral, numeral.get_rect(center=rect.center))

    def draw_game_over(
        self, is_game_over: bool, score_value: int = 0, high_score: int = 0
    ) -> None:
        """Paint the cached veil plus score repeat and restart CTA.

        Args:
            is_game_over: Dead-board flag held by caller.
            score_value: Final score repeated; malformed values coerce to 0.
            high_score: Best score repeated; malformed values coerce to 0.
        """
        import pygame

        if is_game_over is not True:
            return
        try:
            size = (palette.WINDOW_WIDTH, palette.WINDOW_HEIGHT)
            if self._veil is None or self._veil.get_size() != size:
                self._veil = self._build_veil()
            if self._veil is not None:
                self._screen.blit(self._veil, (0, 0))
        except (AttributeError, TypeError, ValueError, pygame.error) as exc:
            sys.stderr.write(f"favur2048: game-over veil blit failed ({exc}); continuing\n")
        if isinstance(score_value, bool) or not isinstance(score_value, int):
            score_value = 0
        if isinstance(high_score, bool) or not isinstance(high_score, int):
            high_score = 0
        cx = palette.WINDOW_WIDTH // 2
        cy = palette.WINDOW_HEIGHT // 2
        over_img = self._score_font.render("Game Over", True, palette.TEXT_LIGHT)
        self._screen.blit(over_img, over_img.get_rect(center=(cx, cy - 60)))
        repeat_img = self._score_font.render(
            f"Score: {score_value}  Best: {high_score}", True, palette.TEXT_LIGHT
        )
        self._screen.blit(repeat_img, repeat_img.get_rect(center=(cx, cy - 20)))
        prompt_img = self._score_font.render(
            "Press R to restart", True, palette.TEXT_LIGHT
        )
        self._screen.blit(prompt_img, prompt_img.get_rect(center=(cx, cy + 20)))
        again = self.get_play_again_rect()
        if again is None:
            return
        self._screen.fill(palette.EMPTY_CELL, again)
        pygame.draw.rect(self._screen, palette.TEXT_LIGHT, again, 2)
        again_img = self._score_font.render("Play Again", True, palette.TEXT_DARK)
        self._screen.blit(again_img, again_img.get_rect(center=again.center))

    def draw_ghost(self, peek: tuple | None) -> None:
        """Paint an outline plus value hint on the peek cell.

        Args:
            peek: Preview tuple (value, row, col) or None.
        """
        import pygame

        if peek is None:
            return
        if not isinstance(peek, (list, tuple)) or len(peek) != 3:
            return
        value, row, col = peek
        if isinstance(row, bool) or isinstance(col, bool):
            return
        if not isinstance(row, int) or not isinstance(col, int):
            return
        if not 0 <= row < palette.GRID_ROWS or not 0 <= col < palette.GRID_COLS:
            return
        x = self._origin_x + col * (self._tile_size + self._gutter)
        y = self._origin_y + row * (self._tile_size + self._gutter)
        rect = pygame.Rect(x, y, self._tile_size, self._tile_size)
        pygame.draw.rect(self._screen, palette.TEXT_LIGHT, rect, 6)
        hint = self._tile_font.render(str(value), True, palette.TEXT_DARK)
        self._screen.blit(hint, hint.get_rect(center=rect.center))


def run_static_window() -> None:
    """Open titled non-resizable window and draw one static frame.

    Side Effects:
        Initializes the display, opens the 700x800 window, draws exactly
        one frame from a live starting Board, and returns with no loop.
    """
    import pygame

    from src.game.board import Board

    pygame.init()
    screen = pygame.display.set_mode(palette.WINDOW_SIZE)
    pygame.display.set_caption(palette.WINDOW_TITLE)
    board = Board()
    board.spawn_tile()
    board.spawn_tile()
    snapshot = [list(row) for row in board._grid]
    renderer = Renderer(screen)
    renderer.draw_frame(snapshot, 0, 0)
