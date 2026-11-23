"""High-resolution PNG export of Plotly figures (kaleido)."""
from __future__ import annotations

import plotly.graph_objects as go


def figure_png(fig: go.Figure, width: int = 1600, height: int = 1000, scale: float = 2.0) -> bytes:
    """PNG bytes at width*scale x height*scale pixels. Raises RuntimeError with a clear message if kaleido is unusable."""
    try:
        return fig.to_image(format="png", width=width, height=height, scale=scale)
    except Exception as e:  # kaleido/Chrome problems surface as many exception types
        raise RuntimeError(f"PNG export failed ({type(e).__name__}: {e}). Is python-kaleido installed in the env?") from None


def png_size(data: bytes) -> tuple[int, int]:
    """(width, height) read from the PNG header."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
