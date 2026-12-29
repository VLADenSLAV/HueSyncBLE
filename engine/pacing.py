def brightness_limits(ceiling):
    if not 13 <= ceiling <= 127:
        raise ValueError("unexpected ceiling")
    return round(0.20 * ceiling), round(ceiling * 0.36)
