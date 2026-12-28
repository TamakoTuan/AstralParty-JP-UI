"""Small schema-independent protobuf wire helpers used for table overlays."""
from dataclasses import dataclass
from typing import List


class WireError(ValueError):
    pass


@dataclass
class Field:
    number: int
    wire: int
    value: object

    def encode(self) -> bytes:
        tag = encode_varint((self.number << 3) | self.wire)
        if self.wire == 0:
            return tag + encode_varint(int(self.value))
        if self.wire == 2:
            return tag + encode_varint(len(self.value)) + self.value
        if self.wire == 1:
            if len(self.value) != 8:
                raise WireError("bad fixed64")
            return tag + self.value
        if self.wire == 5:
            if len(self.value) != 4:
                raise WireError("bad fixed32")
            return tag + self.value
        raise WireError("unsupported wire type %d" % self.wire)


def encode_varint(value: int) -> bytes:
    if value < 0:
        value &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def read_varint(buf: bytes, pos: int):
    value = 0
    shift = 0
    while True:
        if pos >= len(buf) or shift > 70:
            raise WireError("truncated or oversized varint")
        b = buf[pos]
        pos += 1
        value |= (b & 0x7F) << shift
        if b < 0x80:
            return value, pos
        shift += 7


def parse_fields(buf: bytes) -> List[Field]:
    pos = 0
    out = []
    while pos < len(buf):
        tag, pos = read_varint(buf, pos)
        number, wire = tag >> 3, tag & 7
        if number == 0:
            raise WireError("invalid field number zero")
        if wire == 0:
            value, pos = read_varint(buf, pos)
        elif wire == 1:
            value, pos = buf[pos:pos + 8], pos + 8
            if len(value) != 8:
                raise WireError("truncated fixed64")
        elif wire == 2:
            length, pos = read_varint(buf, pos)
            if length > len(buf) - pos:
                raise WireError("truncated length-delimited field")
            value, pos = buf[pos:pos + length], pos + length
        elif wire == 5:
            value, pos = buf[pos:pos + 4], pos + 4
            if len(value) != 4:
                raise WireError("truncated fixed32")
        else:
            raise WireError("unsupported wire type %d" % wire)
        out.append(Field(number, wire, value))
    if pos != len(buf):
        raise WireError("trailing bytes")
    return out


def serialize(fields: List[Field]) -> bytes:
    return b"".join(field.encode() for field in fields)


def text(field: Field) -> str:
    if field.wire != 2:
        raise WireError("not length-delimited")
    return field.value.decode("utf-8")


def set_string(fields: List[Field], number: int, value: str) -> List[Field]:
    """Replace a string field in place (or append if the field was absent)."""
    encoded = value.encode("utf-8")
    out = []
    inserted = False
    for field in fields:
        if field.number == number:
            if not inserted:
                out.append(Field(number, 2, encoded))
                inserted = True
        else:
            out.append(field)
    if not inserted:
        out.append(Field(number, 2, encoded))
    return out
