"""QR code rendering (python3-qrcode; PNG via python3-pillow, falls back to SVG)."""
import base64
import io


def qr_png(data: str) -> bytes:
    import qrcode
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=12, border=2)
    qr.add_data(data)
    qr.make(fit=True)
    buf = io.BytesIO()
    try:
        img = qr.make_image(fill_color="black", back_color="white")  # needs Pillow
    except ImportError:
        from qrcode.image.pure import PyPNGImage  # needs pypng
        img = qr.make_image(image_factory=PyPNGImage)
    img.save(buf)
    return buf.getvalue()


def qr_svg(data: str) -> str:
    import qrcode
    import qrcode.image.svg
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=12, border=2)
    return img.to_string(encoding="unicode")


def qr_png_base64(data: str) -> str:
    try:
        return base64.b64encode(qr_png(data)).decode()
    except Exception:  # missing optional deps: callers can still use the SVG endpoint
        return ""
