"""Cyclic Spectral Coherence (CSC), Spectrogram, Reassigned Spectrogram, and SPWVD.

Optimized for mobile CPU execution using pure NumPy (vectorized 2D/3D tensor operations,
float32/complex64 precision for ARM NEON SIMD) and zero external dependencies (no SciPy, no Matplotlib).
"""

import numpy as np
import io
import json
import zlib
import struct
from typing import Tuple, Optional, Union
from numpy.typing import NDArray

# ---------------------------------------------------------------------------
# Pure NumPy Windowing & Signal Processing Helpers (Replaces SciPy)
# ---------------------------------------------------------------------------

def _hann_window(n: int) -> np.ndarray:
    """Hann window matching scipy.signal.windows.hann(n, sym=True)."""
    if n <= 1:
        return np.ones(n, dtype=np.float32)
    return (0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(n, dtype=np.float32) / (n - 1))).astype(np.float32)


def _analytic_signal_f32(x: np.ndarray) -> np.ndarray:
    """Fast float32 analytic signal (Hilbert transform) via FFT."""
    n = len(x)
    Xf = np.fft.fft(x)
    Xf[1:(n + 1) // 2] *= 2.0
    Xf[(n + 2) // 2:] = 0.0
    return np.fft.ifft(Xf).astype(np.complex64)


def _stft_frames(signal: np.ndarray, fs: float, frame_size: int, hop_size: int):
    """Return the STFT axes and a read-only view of overlapping frames."""
    step = max(1, min(hop_size, frame_size))
    if len(signal) < frame_size:
        signal = np.pad(signal, (0, frame_size - len(signal)), mode='constant')

    frames = np.lib.stride_tricks.sliding_window_view(signal, frame_size)[::step]
    freqs = np.linspace(0, fs / 2.0, frame_size // 2 + 1, dtype=np.float32)
    times = (np.arange(len(frames), dtype=np.float32) * step + frame_size / 2.0) / float(fs)
    return freqs, times, frames


def _stft(frames: np.ndarray, window: np.ndarray, *, complex_output: bool = False):
    """Apply a window and return the one-sided FFT with time along columns."""
    spectrum = np.fft.rfft(frames * window, axis=1).T
    if complex_output:
        return spectrum.astype(np.complex64)
    return np.abs(spectrum).astype(np.float32)


# ---------------------------------------------------------------------------
# Pure Python & NumPy Fast Headless PNG Heatmap Generator (Replaces Matplotlib)
# ---------------------------------------------------------------------------

def _create_jet_lut() -> np.ndarray:
    """Generate 256x3 RGB LUT for the 'jet' colormap."""
    x = np.linspace(0, 1, 256, dtype=np.float32)
    r = np.clip(1.5 - np.abs(4.0 * x - 3.0), 0.0, 1.0)
    g = np.clip(1.5 - np.abs(4.0 * x - 2.0), 0.0, 1.0)
    b = np.clip(1.5 - np.abs(4.0 * x - 1.0), 0.0, 1.0)
    return (np.stack([r, g, b], axis=1) * 255.0).astype(np.uint8)

_JET_LUT = _create_jet_lut()
_INVERTED_JET_LUT = (255 - _JET_LUT).astype(np.uint8)

# 5x7 bitmap font for crisp, dependency-free axis labels and ticks
_FONT_5X7 = {
    ' ': (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
    '0': (0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E),
    '1': (0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E),
    '2': (0x0E, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1F),
    '3': (0x1F, 0x02, 0x04, 0x02, 0x01, 0x11, 0x0E),
    '4': (0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02),
    '5': (0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E),
    '6': (0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E),
    '7': (0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08),
    '8': (0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E),
    '9': (0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C),
    '.': (0x00, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C),
    ',': (0x00, 0x00, 0x00, 0x00, 0x0C, 0x04, 0x08),
    '-': (0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00),
    '+': (0x00, 0x04, 0x04, 0x1F, 0x04, 0x04, 0x00),
    ':': (0x00, 0x0C, 0x0C, 0x00, 0x0C, 0x0C, 0x00),
    '/': (0x01, 0x02, 0x02, 0x04, 0x08, 0x08, 0x10),
    '(': (0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02),
    ')': (0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08),
    '[': (0x0E, 0x08, 0x08, 0x08, 0x08, 0x08, 0x0E),
    ']': (0x0E, 0x02, 0x02, 0x02, 0x02, 0x02, 0x0E),
    '%': (0x18, 0x19, 0x02, 0x04, 0x08, 0x13, 0x03),
    'A': (0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11),
    'B': (0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E),
    'C': (0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E),
    'D': (0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C),
    'E': (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F),
    'F': (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10),
    'G': (0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F),
    'H': (0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11),
    'I': (0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E),
    'J': (0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0C),
    'K': (0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11),
    'L': (0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F),
    'M': (0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11),
    'N': (0x11, 0x11, 0x19, 0x15, 0x13, 0x11, 0x11),
    'O': (0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    'P': (0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10),
    'Q': (0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D),
    'R': (0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11),
    'S': (0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E),
    'T': (0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04),
    'U': (0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    'V': (0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04),
    'W': (0x11, 0x11, 0x11, 0x15, 0x15, 0x1B, 0x11),
    'X': (0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11),
    'Y': (0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04),
    'Z': (0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F),
    'a': (0x00, 0x00, 0x0E, 0x01, 0x0F, 0x11, 0x0F),
    'b': (0x10, 0x10, 0x16, 0x19, 0x11, 0x11, 0x1E),
    'c': (0x00, 0x00, 0x0E, 0x10, 0x10, 0x11, 0x0E),
    'd': (0x01, 0x01, 0x0D, 0x13, 0x11, 0x11, 0x0F),
    'e': (0x00, 0x00, 0x0E, 0x11, 0x1F, 0x10, 0x0E),
    'f': (0x06, 0x09, 0x08, 0x1C, 0x08, 0x08, 0x08),
    'g': (0x00, 0x0F, 0x11, 0x11, 0x0F, 0x01, 0x0E),
    'h': (0x10, 0x10, 0x16, 0x19, 0x11, 0x11, 0x11),
    'i': (0x04, 0x00, 0x0C, 0x04, 0x04, 0x04, 0x0E),
    'j': (0x02, 0x00, 0x06, 0x02, 0x02, 0x12, 0x0C),
    'k': (0x10, 0x10, 0x12, 0x14, 0x18, 0x14, 0x12),
    'l': (0x0C, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E),
    'm': (0x00, 0x00, 0x1A, 0x15, 0x15, 0x11, 0x11),
    'n': (0x00, 0x00, 0x16, 0x19, 0x11, 0x11, 0x11),
    'o': (0x00, 0x00, 0x0E, 0x11, 0x11, 0x11, 0x0E),
    'p': (0x00, 0x00, 0x1E, 0x11, 0x1E, 0x10, 0x10),
    'q': (0x00, 0x00, 0x0F, 0x11, 0x0F, 0x01, 0x01),
    'r': (0x00, 0x00, 0x16, 0x19, 0x10, 0x10, 0x10),
    's': (0x00, 0x00, 0x0F, 0x10, 0x0E, 0x01, 0x1E),
    't': (0x08, 0x08, 0x1C, 0x08, 0x08, 0x09, 0x06),
    'u': (0x00, 0x00, 0x11, 0x11, 0x11, 0x13, 0x0D),
    'v': (0x00, 0x00, 0x11, 0x11, 0x11, 0x0A, 0x04),
    'w': (0x00, 0x00, 0x11, 0x11, 0x15, 0x15, 0x0A),
    'x': (0x00, 0x00, 0x11, 0x0A, 0x04, 0x0A, 0x11),
    'y': (0x00, 0x00, 0x11, 0x11, 0x0F, 0x01, 0x0E),
    'z': (0x00, 0x00, 0x1F, 0x02, 0x04, 0x08, 0x1F),
}


def _render_text_mask(text: str, scale: int = 2) -> np.ndarray:
    """Render ASCII text into a boolean 2D mask (height, width)."""
    if not text:
        return np.zeros((1, 1), dtype=bool)
    char_w, char_h, spacing = 5, 7, 1
    total_w = len(text) * (char_w + spacing) - spacing
    mask = np.zeros((char_h, total_w), dtype=bool)
    for idx, ch in enumerate(text):
        glyph = _FONT_5X7.get(ch, _FONT_5X7[' '])
        x0 = idx * (char_w + spacing)
        for r in range(char_h):
            row_bits = glyph[r]
            for c in range(char_w):
                if (row_bits >> (4 - c)) & 1:
                    mask[r, x0 + c] = True
    if scale > 1:
        mask = np.repeat(np.repeat(mask, scale, axis=0), scale, axis=1)
    return mask


def _draw_text(
    canvas: np.ndarray,
    text: str,
    x: int,
    y: int,
    color=(20, 20, 20),
    scale: int = 2,
    h_align: str = 'left',
    v_align: str = 'top',
    rotate_ccw: bool = False
) -> None:
    """Draw text onto an RGB canvas (H, W, 3) with alignment and optional 90-deg CCW rotation."""
    mask = _render_text_mask(text, scale=scale)
    if rotate_ccw:
        mask = np.rot90(mask, k=1)
    mh, mw = mask.shape

    if h_align == 'center':
        x -= mw // 2
    elif h_align == 'right':
        x -= mw

    if v_align == 'center':
        y -= mh // 2
    elif v_align == 'bottom':
        y -= mh

    ch, cw, _ = canvas.shape
    x0 = max(0, x)
    y0 = max(0, y)
    x1 = min(cw, x + mw)
    y1 = min(ch, y + mh)
    if x1 <= x0 or y1 <= y0:
        return

    sub_mask = mask[y0 - y:y1 - y, x0 - x:x1 - x]
    canvas[y0:y1, x0:x1][sub_mask] = color


def _format_tick(val: float, span: float) -> str:
    """Format axis tick value cleanly based on total axis span."""
    if abs(val) < 1e-9:
        return "0"
    if span >= 50:
        return f"{val:.0f}"
    if span >= 5:
        return f"{val:.1f}"
    return f"{val:.2f}"


def _matrix_to_png_bytes(
    matrix: np.ndarray,
    cmap_type: str = 'jet',
    x_min: float = 0.0,
    x_max: float = 1.0,
    y_min: float = 0.0,
    y_max: float = 1.0,
    x_label: str = "",
    y_label: str = "",
    title: str = "",
    cbar_label: str = "",
    plot_height: int = 420,
    plot_width: int = 680
) -> bytes:
    """Render a 2D float matrix with axes, ticks, labels, and colorbar to PNG bytes (Zero Matplotlib)."""
    matrix = np.asarray(matrix, dtype=np.float32)
    h, w = matrix.shape
    if h == 0 or w == 0:
        return b""

    # Normalize matrix to 0..255 indices
    v_min = float(np.nanmin(matrix))
    v_max = float(np.nanmax(matrix))
    if v_max > v_min:
        norm = np.clip((matrix - v_min) / (v_max - v_min), 0.0, 1.0)
    else:
        norm = np.zeros_like(matrix)

    indices = (norm * 255.0).astype(np.uint8)

    # Flip origin to 'lower' (frequency 0 at bottom)
    indices = np.flipud(indices)

    # Resample heatmap to plot dimensions
    if h != plot_height or w != plot_width:
        row_idx = (np.linspace(0, h - 1, plot_height)).astype(np.int32)
        col_idx = (np.linspace(0, w - 1, plot_width)).astype(np.int32)
        indices = indices[row_idx[:, None], col_idx[None, :]]

    # Apply colormap LUT to get RGB heatmap
    lut = _INVERTED_JET_LUT if cmap_type == 'one_minus_jet' else _JET_LUT
    heatmap_rgb = lut[indices]  # Shape: (plot_height, plot_width, 3)

    # Canvas layout with margins for axes, ticks, labels, title, and colorbar
    margin_left = 100
    margin_top = 46 if title else 24
    margin_bottom = 68
    margin_right = 125

    total_w = margin_left + plot_width + margin_right
    total_h = margin_top + plot_height + margin_bottom

    canvas = np.full((total_h, total_w, 3), 255, dtype=np.uint8)

    # Place heatmap
    px0, py0 = margin_left, margin_top
    px1, py1 = px0 + plot_width, py0 + plot_height
    canvas[py0:py1, px0:px1] = heatmap_rgb

    # Draw black border around plot area (2px)
    border_col = (30, 30, 30)
    canvas[py0 - 2:py0, px0 - 2:px1 + 2] = border_col
    canvas[py1:py1 + 2, px0 - 2:px1 + 2] = border_col
    canvas[py0 - 2:py1 + 2, px0 - 2:px0] = border_col
    canvas[py0 - 2:py1 + 2, px1:px1 + 2] = border_col

    # Title
    if title:
        _draw_text(canvas, title, px0 + plot_width // 2, margin_top // 2, color=border_col, scale=2, h_align='center', v_align='center')

    # X-axis ticks & labels
    if x_max <= x_min:
        x_max = x_min + 1.0
    x_span = x_max - x_min
    num_xticks = 6
    for i in range(num_xticks):
        frac = i / (num_xticks - 1)
        tx = int(round(px0 + frac * (plot_width - 1)))
        val = x_min + frac * x_span
        canvas[py1 + 2:py1 + 8, tx - 1:tx + 1] = border_col
        _draw_text(canvas, _format_tick(val, x_span), tx, py1 + 12, color=border_col, scale=2, h_align='center', v_align='top')

    if x_label:
        _draw_text(canvas, x_label, px0 + plot_width // 2, total_h - 10, color=border_col, scale=2, h_align='center', v_align='bottom')

    # Y-axis ticks & labels
    if y_max <= y_min:
        y_max = y_min + 1.0
    y_span = y_max - y_min
    num_yticks = 6
    for i in range(num_yticks):
        frac = i / (num_yticks - 1)
        ty = int(round(py1 - 1 - frac * (plot_height - 1)))
        val = y_min + frac * y_span
        canvas[ty - 1:ty + 1, px0 - 8:px0 - 2] = border_col
        _draw_text(canvas, _format_tick(val, y_span), px0 - 12, ty, color=border_col, scale=2, h_align='right', v_align='center')

    if y_label:
        _draw_text(canvas, y_label, 14, py0 + plot_height // 2, color=border_col, scale=2, h_align='left', v_align='center', rotate_ccw=True)

    # Colorbar on the right
    cb_x0 = px1 + 20
    cb_w = 18
    cb_x1 = cb_x0 + cb_w
    cb_grad = np.linspace(255, 0, plot_height).astype(np.uint8)[:, None]
    cb_rgb = lut[np.repeat(cb_grad, cb_w, axis=1)]
    canvas[py0:py1, cb_x0:cb_x1] = cb_rgb
    canvas[py0 - 1:py0, cb_x0 - 1:cb_x1 + 1] = border_col
    canvas[py1:py1 + 1, cb_x0 - 1:cb_x1 + 1] = border_col
    canvas[py0 - 1:py1 + 1, cb_x0 - 1:cb_x0] = border_col
    canvas[py0 - 1:py1 + 1, cb_x1:cb_x1 + 1] = border_col

    v_span = v_max - v_min if v_max > v_min else 1.0
    for frac in (0.0, 0.5, 1.0):
        ty = int(round(py1 - 1 - frac * (plot_height - 1)))
        val = v_min + frac * (v_max - v_min)
        canvas[ty:ty + 2, cb_x1 + 1:cb_x1 + 5] = border_col
        _draw_text(canvas, _format_tick(val, v_span), cb_x1 + 8, ty, color=border_col, scale=2, h_align='left', v_align='center')

    if cbar_label:
        _draw_text(canvas, cbar_label, total_w - 10, py0 + plot_height // 2, color=border_col, scale=2, h_align='right', v_align='center', rotate_ccw=True)

    # Encode raw uncompressed scanlines with filter byte 0 (None)
    h_out, w_out, _ = canvas.shape
    raw_scanlines = bytearray()
    for row in range(h_out):
        raw_scanlines.append(0)  # Filter type 0
        raw_scanlines.extend(canvas[row].tobytes())

    compressed_idat = zlib.compress(bytes(raw_scanlines), level=6)

    # Construct standard PNG format chunks
    png = bytearray(b'\x89PNG\r\n\x1a\n')

    def make_chunk(chunk_type: bytes, data: bytes):
        length = len(data)
        crc = zlib.crc32(chunk_type + data) & 0xffffffff
        return struct.pack(">I", length) + chunk_type + data + struct.pack(">I", crc)

    # IHDR chunk: width, height, bit_depth=8, color_type=2 (RGB), compression=0, filter=0, interlace=0
    ihdr_data = struct.pack(">IIBBBBB", w_out, h_out, 8, 2, 0, 0, 0)
    png.extend(make_chunk(b'IHDR', ihdr_data))
    png.extend(make_chunk(b'IDAT', compressed_idat))
    png.extend(make_chunk(b'IEND', b''))

    return bytes(png)


# ---------------------------------------------------------------------------
# Signal Processing Algorithms
# ---------------------------------------------------------------------------

def spectral_coh(
    x: NDArray[np.float32],
    alphamin: float = 1,
    alphamax: float = 150,
    nfft: int = 512,
    okno: int = 512,
    fs: float = 1,
    nover: int = 450
) -> Tuple[NDArray[np.complex64], NDArray[np.float32], NDArray[np.float32]]:
    """Compute the Cyclic Spectral Coherence matrix using batched 3D tensor FFTs."""
    l = len(x)
    x = np.asarray(x, dtype=np.float32)
    x = _analytic_signal_f32(x * _hann_window(l))

    bmin = round(alphamin * l / fs)
    bmax = round(alphamax * l / fs)
    all_k = np.arange(bmin, bmax + 1, dtype=np.float32)
    all_alphas = all_k * (1.0 / l)

    step = okno - nover
    window = _hann_window(okno)
    if l < okno:
        raise ValueError("Cyclic spectral coherence requires at least one full window")
    frames = np.lib.stride_tricks.sliding_window_view(x, okno)[::step]
    offsets = np.arange(okno, dtype=np.float32)
    frame_starts = np.arange(len(frames), dtype=np.float32) * step

    SC = np.empty((nfft // 2, len(all_alphas)), dtype=np.complex64)
    # Bound each FFT tensor to about 16 MiB (NumPy 1.x uses complex128).
    element_budget = 1 << 20
    frame_width = max(okno, nfft)
    batch_size = max(1, min(32, element_budget // (frame_width * min(32, len(frames)))))
    frames_per_block = max(1, element_budget // (batch_size * frame_width))
    for b_start in range(0, len(all_alphas), batch_size):
        b_end = min(b_start + batch_size, len(all_alphas))
        alphas = all_alphas[b_start:b_end]
        phase_l = np.exp(1j * np.pi * alphas[:, None, None] * offsets[None, None, :])
        phase_l_conj = phase_l.conj()

        Syx = np.zeros((len(alphas), nfft), dtype=np.complex128)
        Sy = np.zeros(Syx.shape, dtype=np.float64)
        Sx = np.zeros_like(Sy)
        for start in range(0, len(frames), frames_per_block):
            end = min(start + frames_per_block, len(frames))
            windowed = frames[start:end] * window
            phase_m = np.exp(-2j * np.pi * alphas[:, None] * frame_starts[None, start:end])

            U = np.fft.fft(windowed[None, :, :] * phase_l_conj, n=nfft, axis=2)
            V = np.fft.fft(windowed[None, :, :] * phase_l, n=nfft, axis=2)
            Sy += np.sum(np.abs(U)**2, axis=1)
            Sx += np.sum(np.abs(V)**2, axis=1)
            np.conjugate(V, out=V)
            U *= V
            Syx += np.matmul(phase_m[:, None, :], U).squeeze(1)
            del U, V

        Coh = Syx / np.sqrt(Sy * Sx)
        SC[:, b_start:b_end] = Coh[:, :nfft // 2].T

    f = np.linspace(0, fs / 2, nfft // 2, dtype=np.float32)
    a = (all_k * (fs / l)).astype(np.float32)
    
    return SC, f, a


def compute_spectrogram(raw_pcm_bytes, sample_rate, fft_size, hop_size):
    if isinstance(raw_pcm_bytes, (bytes, bytearray)):
        shorts = np.frombuffer(raw_pcm_bytes, dtype=np.int16)
        signal = shorts.astype(np.float32) * (1.0 / 32768.0)
    else:
        signal = np.asarray(raw_pcm_bytes, dtype=np.float32)
        
    f, t, frames = _stft_frames(signal, sample_rate, fft_size, hop_size)
    Sxx = _stft(frames, _hann_window(fft_size))
    
    # Fast vectorized log-scale dB
    Sxx_db = 10 * np.log10(np.abs(Sxx) + 1e-10)
    
    # Render PNG image bytes directly with axes and colorbar
    t_min = float(t[0]) if len(t) > 0 else 0.0
    t_max = float(t[-1]) if len(t) > 1 else t_min + len(signal) / float(sample_rate)
    f_min = float(f[0]) / 1000.0 if len(f) > 0 else 0.0
    f_max = float(f[-1]) / 1000.0 if len(f) > 0 else (sample_rate / 2000.0)
    img_bytes = _matrix_to_png_bytes(
        Sxx_db,
        cmap_type='jet',
        x_min=t_min,
        x_max=t_max,
        y_min=f_min,
        y_max=f_max,
        x_label='Time [s]',
        y_label='Frequency [kHz]',
        title='Spectrogram (STFT)',
        cbar_label='dB'
    )
    
    max_idx = np.unravel_index(np.argmax(np.abs(Sxx), axis=None), Sxx.shape)
    max_bin = max_idx[0]
    dominant_freq_hz = float((max_bin * sample_rate) / fft_size)
    
    return {
        "image_bytes": img_bytes,
        "dominant_freq_hz": dominant_freq_hz
    }


def compute_reassigned_spectrogram(raw_pcm_bytes, sample_rate, fft_size=512, hop_size=256):
    if isinstance(raw_pcm_bytes, (bytes, bytearray)):
        shorts = np.frombuffer(raw_pcm_bytes, dtype=np.int16)
        signal = shorts.astype(np.float32) * (1.0 / 32768.0)
    else:
        signal = np.asarray(raw_pcm_bytes, dtype=np.float32)

    n_fft = int(fft_size) if fft_size > 0 else 512
    step = int(hop_size) if hop_size > 0 else 256

    # Standard Gaussian analysis window h(t), derivative dh(t), and time-ramped th(t)
    std = n_fft / 6.0
    M = np.arange(n_fft, dtype=np.float32) - (n_fft - 1) / 2.0
    w = np.exp(-0.5 * (M / std) ** 2).astype(np.float32)
    dw = (- (M / (std ** 2)) * w).astype(np.float32)
    tw = (M * w).astype(np.float32)

    # All three transforms use the same frame boundaries.
    f, t, frames = _stft_frames(signal, sample_rate, n_fft, step)
    S = _stft(frames, w, complex_output=True)
    St = _stft(frames, tw, complex_output=True)
    Sdt = _stft(frames, dw, complex_output=True)

    eps = 1e-12
    mag_sq = (np.abs(S) ** 2).astype(np.float32)

    # Reassigned coordinates (Auger-Flandrin formulation)
    t_hat = t[None, :] + np.real(St / (S + eps)) / float(sample_rate)
    f_hat = f[:, None] - np.imag(Sdt / (S + eps)) / (2.0 * np.pi)

    # Reassign energy into standard (f, t) grid
    num_f = len(f)
    num_t = len(t)
    dt = float(t[1] - t[0]) if num_t > 1 else 1.0 / float(sample_rate)
    df = float(f[1] - f[0]) if num_f > 1 else 1.0

    t_idx = np.round((t_hat - t[0]) / dt).astype(np.int32)
    f_idx = np.round((f_hat - f[0]) / df).astype(np.int32)

    valid = (t_idx >= 0) & (t_idx < num_t) & (f_idx >= 0) & (f_idx < num_f)
    reassigned_matrix = np.zeros((num_f, num_t), dtype=np.float32)
    np.add.at(reassigned_matrix, (f_idx[valid], t_idx[valid]), mag_sq[valid])

    # Convert energy to dB
    Sxx_db = 10.0 * np.log10(reassigned_matrix + 1e-10)

    # Render PNG image bytes directly with axes and colorbar
    t_min = float(t[0]) if len(t) > 0 else 0.0
    t_max = float(t[-1]) if len(t) > 1 else t_min + len(signal) / float(sample_rate)
    f_min = float(f[0]) / 1000.0 if len(f) > 0 else 0.0
    f_max = float(f[-1]) / 1000.0 if len(f) > 0 else (sample_rate / 2000.0)
    img_bytes = _matrix_to_png_bytes(
        Sxx_db,
        cmap_type='jet',
        x_min=t_min,
        x_max=t_max,
        y_min=f_min,
        y_max=f_max,
        x_label='Time [s]',
        y_label='Frequency [kHz]',
        title='Reassigned Spectrogram',
        cbar_label='dB'
    )

    max_idx = np.unravel_index(np.argmax(reassigned_matrix, axis=None), reassigned_matrix.shape)
    max_bin = max_idx[0]
    dominant_freq_hz = float(f[max_bin]) if max_bin < len(f) else 0.0

    return {
        "image_bytes": img_bytes,
        "dominant_freq_hz": dominant_freq_hz
    }


def _spwvd_fast(x: np.ndarray, fs: float, n_freq: int = 256, g_len: int = 501, h_len: int = 501):
    """Compute Smoothed Pseudo Wigner-Ville Distribution (SPWVD) efficiently."""
    n = len(x)
    z = _analytic_signal_f32(x)
    
    # Time smoothing window g (length g_len, odd)
    g = _hann_window(g_len)
    g = g / np.sum(g)
    g_half = g_len // 2
    
    # Frequency smoothing window h (length h_len, odd)
    h = _hann_window(h_len)
    h = h / h[h_len // 2]
    h_half = h_len // 2
    
    correlations = np.zeros((n_freq, n), dtype=np.complex64, order='F')
    max_lag = min((n - 1) // 2, h_half)
    # Smooth each lag across time in one convolution. Reverse g because
    # the original sum uses g[mu + g_half] at time t + mu.
    kernel = g[::-1].astype(np.complex64)
    for tau in range(-max_lag, max_lag + 1):
        lag = abs(tau)
        if lag == 0:
            products = z * z.conj()
        else:
            products = z[2 * lag:] * z[:-2 * lag].conj()
            if tau < 0:
                products = products.conj()
        smoothed = np.convolve(products, kernel, mode='full')
        # Ascending lag order preserves which lag wins when FFT bins wrap.
        correlations[tau % n_freq, lag:n - lag] = (
            h[tau + h_half] * smoothed[g_half:g_half + len(products)]
        )

    # The original skips the first and last time bins.
    correlations[:, 0] = 0
    correlations[:, -1] = 0
    tfr = np.empty((n_freq // 2, n), dtype=np.float32)
    for start in range(0, n, 256):
        end = min(start + 256, n)
        tfr[:, start:end] = np.fft.fft(correlations[:, start:end], axis=0).real[:n_freq // 2]

    f = np.linspace(0, fs / 2.0, n_freq // 2, dtype=np.float32)
    t = np.arange(n, dtype=np.float32) / fs
    return f, t, tfr


def compute_spwvd(raw_pcm_bytes, sample_rate, fft_size=512, hop_size=256, target_len=5000):
    if isinstance(raw_pcm_bytes, (bytes, bytearray)):
        shorts = np.frombuffer(raw_pcm_bytes, dtype=np.int16)
        signal = shorts.astype(np.float32) * (1.0 / 32768.0)
    else:
        signal = np.asarray(raw_pcm_bytes, dtype=np.float32)

    # Cap processing length for fast responsive UI
    max_dur = 2.0
    max_samples = min(len(signal), int(max_dur * sample_rate))
    proc_signal = signal[:max_samples]

    target_len = int(target_len)
    if len(proc_signal) > target_len:
        step_ds = int(np.ceil(len(proc_signal) / target_len))
        proc_signal = proc_signal[::step_ds]
        effective_fs = sample_rate / step_ds
    else:
        effective_fs = sample_rate

    # Compute SPWVD using fast vectorized implementation
    f, t, spwvd_matrix = _spwvd_fast(proc_signal, effective_fs, n_freq=min(fft_size, 256))

    # Convert to log scale / dB similar to spectrogram
    spwvd_plot = np.asarray(spwvd_matrix, dtype=np.float32)
    spwvd_plot = np.maximum(spwvd_plot, 0)
    spwvd_db = 10.0 * np.log10(spwvd_plot + 1e-10)

    # Render PNG image bytes directly with axes and colorbar
    t_min = float(t[0]) if len(t) > 0 else 0.0
    t_max = float(t[-1]) if len(t) > 1 else t_min + len(proc_signal) / float(effective_fs)
    f_min = float(f[0]) / 1000.0 if len(f) > 0 else 0.0
    f_max = float(f[-1]) / 1000.0 if len(f) > 0 else (effective_fs / 2000.0)
    img_bytes = _matrix_to_png_bytes(
        spwvd_db,
        cmap_type='jet',
        x_min=t_min,
        x_max=t_max,
        y_min=f_min,
        y_max=f_max,
        x_label='Time [s]',
        y_label='Frequency [kHz]',
        title='SPWVD',
        cbar_label='dB'
    )

    max_idx = np.unravel_index(np.argmax(spwvd_plot, axis=None), spwvd_plot.shape)
    max_freq_bin = max_idx[0]
    dominant_freq_hz = float(f[max_freq_bin]) if max_freq_bin < len(f) else 0.0

    return {
        "image_bytes": img_bytes,
        "dominant_freq_hz": dominant_freq_hz
    }


def compute_cyclic_spectral_coherence(raw_pcm_bytes, sample_rate, params_json):
    if isinstance(raw_pcm_bytes, (bytes, bytearray)):
        shorts = np.frombuffer(raw_pcm_bytes, dtype=np.int16)
        signal = shorts.astype(np.float32) * (1.0 / 32768.0)
    else:
        signal = np.asarray(raw_pcm_bytes, dtype=np.float32)
        
    if isinstance(params_json, str):
        params = json.loads(params_json)
    else:
        params = params_json or {}
        
    min_alpha = params.get("min_alpha", 1)
    max_alpha = params.get("max_alpha", 150)
    window = params.get("window", 512)
    overlap = params.get("overlap", 450)
    
    SC, f, a = spectral_coh(
        signal[:min(len(signal), round(3 * sample_rate))],
        alphamin=min_alpha,
        alphamax=max_alpha,
        nfft=window,
        okno=window,
        fs=sample_rate,
        nover=overlap
    )
    csc_map = np.abs(SC)
    
    # Render PNG image bytes directly using inverted jet (1 - jet) colormap with axes and colorbar
    a_min = float(a[0]) if len(a) > 0 else float(min_alpha)
    a_max = float(a[-1]) if len(a) > 1 else float(max_alpha)
    f_min = float(f[0]) / 1000.0 if len(f) > 0 else 0.0
    f_max = float(f[-1]) / 1000.0 if len(f) > 0 else (sample_rate / 2000.0)
    img_bytes = _matrix_to_png_bytes(
        csc_map,
        cmap_type='one_minus_jet',
        x_min=a_min,
        x_max=a_max,
        y_min=f_min,
        y_max=f_max,
        x_label='Cyclic Frequency (alpha) [Hz]',
        y_label='Carrier Frequency (f) [kHz]',
        title='Cyclic Spectral Coherence (CSC)',
        cbar_label='Coherence'
    )
    
    max_idx = np.unravel_index(np.argmax(csc_map, axis=None), csc_map.shape)
    max_bin = max_idx[0]
    dominant_freq_hz = float((max_bin * sample_rate) / window)
    
    return {
        "image_bytes": img_bytes,
        "dominant_freq_hz": dominant_freq_hz
    }


def compute_envelope_spectrum_live(raw_pcm_bytes_or_floats, sample_rate, max_freq=300):
    if isinstance(raw_pcm_bytes_or_floats, (bytes, bytearray)):
        shorts = np.frombuffer(raw_pcm_bytes_or_floats, dtype=np.int16)
        signal = shorts.astype(np.float32) * (1.0 / 32768.0)
    else:
        signal = np.asarray(raw_pcm_bytes_or_floats, dtype=np.float32)
    
    n = len(signal)
    if n < 2:
        return {"frequencies": [], "amplitudes": []}
        
    analytic = _analytic_signal_f32(signal)
    env = np.abs(analytic).astype(np.float32)
    env -= np.mean(env)
    
    # Real FFT only
    fft_vals = np.fft.rfft(env)
    
    # Truncate to max_freq before building return lists
    df = float(sample_rate) / n
    k_max = int(float(max_freq) / df) + 1
    k_max = min(k_max, len(fft_vals))
    
    amps = (2.0 / n) * np.abs(fft_vals[:k_max])
    if len(amps) >= 4:
        amps[:4] = 0.0
    freqs = np.arange(k_max, dtype=np.float32) * df
    
    return {
        "frequencies": freqs.tolist(),
        "amplitudes": amps.tolist()
    }
