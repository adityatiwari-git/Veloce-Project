"""Allowlisted color, surface, and typography presets for portfolio customization."""

from typing import Any

ACCENT_PRESETS: dict[str, dict[str, str]] = {
    "cobalt": {
        "label": "Cobalt",
        "hex": "#1d4ed8",
        "hover": "#1e40af",
        "soft": "#eff6ff",
        "on_accent": "#ffffff",
        "dark_hex": "#60a5fa",
        "dark_hover": "#93c5fd",
        "dark_soft": "#172554",
        "dark_on_accent": "#0b1220",
    },
    "emerald": {
        "label": "Emerald",
        "hex": "#047857",
        "hover": "#065f46",
        "soft": "#ecfdf5",
        "on_accent": "#ffffff",
        "dark_hex": "#34d399",
        "dark_hover": "#6ee7b7",
        "dark_soft": "#052e23",
        "dark_on_accent": "#0b1220",
    },
    "terracotta": {
        "label": "Terracotta",
        "hex": "#c2410c",
        "hover": "#9a3412",
        "soft": "#fff7ed",
        "on_accent": "#ffffff",
        "dark_hex": "#fb923c",
        "dark_hover": "#fdba74",
        "dark_soft": "#431407",
        "dark_on_accent": "#0b1220",
    },
    "burgundy": {
        "label": "Burgundy",
        "hex": "#9f1239",
        "hover": "#881337",
        "soft": "#fff1f2",
        "on_accent": "#ffffff",
        "dark_hex": "#fb7185",
        "dark_hover": "#fda4af",
        "dark_soft": "#4c0519",
        "dark_on_accent": "#0b1220",
    },
    "amber": {
        "label": "Ochre",
        "hex": "#b45309",
        "hover": "#92400e",
        "soft": "#fffbeb",
        "on_accent": "#ffffff",
        "dark_hex": "#fbbf24",
        "dark_hover": "#fcd34d",
        "dark_soft": "#451a03",
        "dark_on_accent": "#0b1220",
    },
    "slate": {
        "label": "Graphite",
        "hex": "#334155",
        "hover": "#1e293b",
        "soft": "#f1f5f9",
        "on_accent": "#ffffff",
        "dark_hex": "#cbd5e1",
        "dark_hover": "#e2e8f0",
        "dark_soft": "#1e293b",
        "dark_on_accent": "#0b1220",
    },
}

SURFACE_PRESETS: dict[str, dict[str, str]] = {
    "paper": {
        "label": "Warm Paper",
        "swatch": "#f6f4ef",
        "bg": "#f6f4ef",
        "surface": "#ffffff",
        "text": "#0f172a",
        "muted": "#475569",
        "border": "#e5e0d5",
        "is_dark": "false",
    },
    "crisp": {
        "label": "Daylight",
        "swatch": "#f8fafc",
        "bg": "#f8fafc",
        "surface": "#ffffff",
        "text": "#0f172a",
        "muted": "#475569",
        "border": "#e2e8f0",
        "is_dark": "false",
    },
    "midnight": {
        "label": "Midnight",
        "swatch": "#0b1220",
        "bg": "#0b1220",
        "surface": "#121b2e",
        "text": "#f1f5f9",
        "muted": "#94a3b8",
        "border": "#223049",
        "is_dark": "true",
    },
}

FONT_PRESETS: dict[str, dict[str, str]] = {
    "modern": {
        "label": "Modern Sans",
        "sample": "Clean geometric",
        "heading": '"Plus Jakarta Sans", ui-sans-serif, system-ui, -apple-system, sans-serif',
        "body": '"Plus Jakarta Sans", ui-sans-serif, system-ui, -apple-system, sans-serif',
        "mono": '"JetBrains Mono", ui-monospace, SFMono-Regular, Consolas, monospace',
    },
    "editorial": {
        "label": "Editorial Serif",
        "sample": "Serif display",
        "heading": '"Instrument Serif", Georgia, Cambria, "Times New Roman", serif',
        "body": '"Plus Jakarta Sans", ui-sans-serif, system-ui, -apple-system, sans-serif',
        "mono": '"JetBrains Mono", ui-monospace, SFMono-Regular, Consolas, monospace',
    },
    "classic": {
        "label": "Classic Book",
        "sample": "Timeless serif",
        "heading": 'Georgia, Cambria, "Times New Roman", serif',
        "body": 'Georgia, Cambria, "Times New Roman", serif',
        "mono": '"JetBrains Mono", ui-monospace, SFMono-Regular, Consolas, monospace',
    },
    "technical": {
        "label": "Technical",
        "sample": "Sans + mono meta",
        "heading": '"Plus Jakarta Sans", ui-sans-serif, system-ui, -apple-system, sans-serif',
        "body": '"Plus Jakarta Sans", ui-sans-serif, system-ui, -apple-system, sans-serif',
        "mono": '"JetBrains Mono", ui-monospace, SFMono-Regular, Consolas, monospace',
    },
}

DEFAULT_DESIGN: dict[str, str] = {
    "accent": "cobalt",
    "surface": "paper",
    "font_pair": "modern",
}


def sanitize_design_options(raw_design: Any) -> dict[str, str]:
    """Return validated design preset keys falling back safely to defaults."""
    data = raw_design if isinstance(raw_design, dict) else {}
    accent = str(data.get("accent", "")).strip().lower()
    surface = str(data.get("surface", "")).strip().lower()
    font_pair = str(data.get("font_pair", "")).strip().lower()
    return {
        "accent": accent if accent in ACCENT_PRESETS else DEFAULT_DESIGN["accent"],
        "surface": surface if surface in SURFACE_PRESETS else DEFAULT_DESIGN["surface"],
        "font_pair": font_pair if font_pair in FONT_PRESETS else DEFAULT_DESIGN["font_pair"],
    }


def resolve_design_vars(raw_design: Any) -> dict[str, str]:
    """Map validated design keys to safe WCAG-checked CSS custom property values."""
    keys = sanitize_design_options(raw_design)
    accent = ACCENT_PRESETS[keys["accent"]]
    surface = SURFACE_PRESETS[keys["surface"]]
    font = FONT_PRESETS[keys["font_pair"]]
    is_dark = surface["is_dark"] == "true"
    return {
        **keys,
        "bg": surface["bg"],
        "surface_color": surface["surface"],
        "text": surface["text"],
        "muted": surface["muted"],
        "border": surface["border"],
        "accent_hex": accent["dark_hex"] if is_dark else accent["hex"],
        "accent_hover": accent["dark_hover"] if is_dark else accent["hover"],
        "accent_soft": accent["dark_soft"] if is_dark else accent["soft"],
        "on_accent": accent["dark_on_accent"] if is_dark else accent["on_accent"],
        "font_heading": font["heading"],
        "font_body": font["body"],
        "font_mono": font["mono"],
        "is_dark": surface["is_dark"],
    }
