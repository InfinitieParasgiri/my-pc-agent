"""Token-efficient accessibility tree representation, ref mapping, and diffing."""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass
class UiElement:
    ref: str
    role: str
    title: str = ""
    value: str = ""
    bounds: Tuple[int, int, int, int] = (0, 0, 0, 0)  # x, y, width, height
    enabled: bool = True
    focused: bool = False
    depth: int = 0
    actions: List[str] = field(default_factory=list)

    @property
    def center(self) -> Tuple[int, int]:
        x, y, w, h = self.bounds
        return (x + w // 2, y + h // 2)

    def signature(self) -> str:
        """Stable key used to match elements across snapshots for diffing."""
        return f"{self.depth}|{self.role}|{self.title}"

    def compact_line(self) -> str:
        parts = [f"[{self.ref}]", self.role or "Element"]
        if self.title:
            clean_title = self.title.replace("\n", " ").strip()
            if len(clean_title) > 60:
                clean_title = clean_title[:57] + "..."
            parts.append(f'"{clean_title}"')
        if self.value:
            clean_value = str(self.value).replace("\n", " ").strip()
            if len(clean_value) > 40:
                clean_value = clean_value[:37] + "..."
            parts.append(f"val={clean_value!r}")
        x, y, w, h = self.bounds
        if w > 0 and h > 0:
            parts.append(f"({x},{y} {w}x{h})")
        flags = []
        if not self.enabled:
            flags.append("disabled")
        if self.focused:
            flags.append("focused")
        if flags:
            parts.append("[" + ",".join(flags) + "]")
        return " ".join(parts)

    def state_tuple(self) -> tuple:
        return (self.value, self.enabled, self.focused, self.bounds)


def assign_refs(elements: List[UiElement]) -> List[UiElement]:
    for idx, elem in enumerate(elements, start=1):
        elem.ref = f"e{idx}"
    return elements


class AxStateTracker:
    """Stores the last accessibility snapshot per window and computes minimal diffs."""

    def __init__(self):
        self._snapshots: Dict[str, List[UiElement]] = {}
        self._ref_maps: Dict[str, Dict[str, UiElement]] = {}
        self._latest_key: Optional[str] = None

    def record(self, window_key: str, elements: List[UiElement], diff_only: bool = True) -> dict:
        assign_refs(elements)
        prev = self._snapshots.get(window_key)
        self._snapshots[window_key] = elements
        self._ref_maps[window_key] = {el.ref: el for el in elements}
        self._latest_key = window_key

        if not diff_only or prev is None:
            lines = [el.compact_line() for el in elements]
            return {
                "mode": "full",
                "window_key": window_key,
                "count": len(elements),
                "added": len(elements),
                "changed": 0,
                "removed": 0,
                "tree": "\n".join(lines),
            }

        prev_by_sig: Dict[str, UiElement] = {}
        for el in prev:
            prev_by_sig.setdefault(el.signature(), el)

        curr_by_sig: Dict[str, UiElement] = {}
        diff_lines: List[str] = []
        added = 0
        changed = 0

        for el in elements:
            sig = el.signature()
            curr_by_sig.setdefault(sig, el)
            old = prev_by_sig.get(sig)
            if old is None:
                added += 1
                diff_lines.append("+ " + el.compact_line())
            elif old.state_tuple() != el.state_tuple():
                changed += 1
                diff_lines.append("~ " + el.compact_line())

        removed = 0
        for sig, old in prev_by_sig.items():
            if sig not in curr_by_sig:
                removed += 1
                diff_lines.append("- " + old.compact_line())

        return {
            "mode": "diff",
            "window_key": window_key,
            "count": len(elements),
            "added": added,
            "changed": changed,
            "removed": removed,
            "tree": "\n".join(diff_lines) if diff_lines else "(no UI changes)",
        }

    def get_element(self, ref: str, window_key: Optional[str] = None) -> Optional[UiElement]:
        key = window_key or self._latest_key
        if not key:
            return None
        return self._ref_maps.get(key, {}).get(ref)

    def clear(self, window_key: Optional[str] = None) -> None:
        if window_key is None:
            self._snapshots.clear()
            self._ref_maps.clear()
            self._latest_key = None
        else:
            self._snapshots.pop(window_key, None)
            self._ref_maps.pop(window_key, None)
            if self._latest_key == window_key:
                self._latest_key = next(iter(self._snapshots), None)
