"""Decode Mutter's SelectionOwnerChanged mime-types without changing order."""


def decode_mime_types(value):
    # Mutter 50.1 emits (^as), a single-element tuple wrapping the array,
    # while its D-Bus documentation describes an array of strings (as).
    if isinstance(value, (tuple, list)) and len(value) == 1 and isinstance(value[0], (tuple, list)):
        value = value[0]
    if not isinstance(value, (tuple, list)) or not all(isinstance(mime, str) and mime for mime in value):
        raise ValueError(f"Unexpected MIME list shape: {value!r}")
    return list(value)
