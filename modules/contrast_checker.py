
def get_luminance(rgb):

    values = [int(value) / 255 for value in rgb]

    linear_values = []

    for value in values:
        if value <= 0.04045:
            linear = value / 12.92
        else:
            linear = ((value + 0.055) / 1.055) ** 2.4

        linear_values.append(linear)

    luminance = (
        0.2126 * linear_values[0]
        + 0.7152 * linear_values[1]
        + 0.0722 * linear_values[2]
    )

    return luminance


def calculate_contrast(color1, color2):

    luminance1 = get_luminance(color1)
    luminance2 = get_luminance(color2)

    lighter = max(luminance1, luminance2)
    darker = min(luminance1, luminance2)

    ratio = (lighter + 0.05) / (darker + 0.05)

    return round(ratio, 2)


def check_contrast(
    text_color,
    background_color,
    font_size=16,
    font_weight="400"
):

    ratio = calculate_contrast(
        text_color,
        background_color
    )

    # Convert CSS pixel size to points.
    font_size_pt = float(font_size) * 0.75

    try:
        weight = int(font_weight)
    except (ValueError, TypeError):
        weight = 400

    # WCAG AA large-text thresholds.
    is_large_text = (
        font_size_pt >= 18
        or (font_size_pt >= 14 and weight >= 700)
    )

    if is_large_text:
        required_ratio = 3.0
        text_type = "Large Text"
    else:
        required_ratio = 4.5
        text_type = "Normal Text"

    if ratio >= required_ratio:
        status = "PASS"
    else:
        status = "FAIL"

    return {
        "contrast_ratio": ratio,
        "required_ratio": required_ratio,
        "text_type": text_type,
        "status": status
    }
