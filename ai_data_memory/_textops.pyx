# cython: language_level=3, boundscheck=False, wraparound=False
"""Unicode whitespace hot loop; behavior matches textops Python fallback."""

cpdef str normalize_text(str text):
    cdef list output = []
    cdef bint pending_space = False
    cdef Py_ssize_t index, length = len(text)
    cdef Py_UCS4 character
    for index in range(length):
        character = text[index]
        if character.isspace():
            pending_space = bool(output)
        else:
            if pending_space:
                output.append(" ")
                pending_space = False
            output.append(chr(character))
    return "".join(output)
