from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class Status(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    STATUS_UNSPECIFIED: _ClassVar[Status]
    STATUS_UNKNOWN: _ClassVar[Status]
    STATUS_WAITING: _ClassVar[Status]
    STATUS_LOCATED: _ClassVar[Status]
    STATUS_NOT_FOUND: _ClassVar[Status]

class Source(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    SOURCE_UNSPECIFIED: _ClassVar[Source]
    SOURCE_REGISTER: _ClassVar[Source]
    SOURCE_GEOAPIFY: _ClassVar[Source]
STATUS_UNSPECIFIED: Status
STATUS_UNKNOWN: Status
STATUS_WAITING: Status
STATUS_LOCATED: Status
STATUS_NOT_FOUND: Status
SOURCE_UNSPECIFIED: Source
SOURCE_REGISTER: Source
SOURCE_GEOAPIFY: Source

class Recipient(_message.Message):
    __slots__ = ("name", "address")
    NAME_FIELD_NUMBER: _ClassVar[int]
    ADDRESS_FIELD_NUMBER: _ClassVar[int]
    name: str
    address: str
    def __init__(self, name: _Optional[str] = ..., address: _Optional[str] = ...) -> None: ...

class LocateRequest(_message.Message):
    __slots__ = ("recipients",)
    RECIPIENTS_FIELD_NUMBER: _ClassVar[int]
    recipients: _containers.RepeatedCompositeFieldContainer[Recipient]
    def __init__(self, recipients: _Optional[_Iterable[_Union[Recipient, _Mapping]]] = ...) -> None: ...

class LocateResponse(_message.Message):
    __slots__ = ("locations",)
    LOCATIONS_FIELD_NUMBER: _ClassVar[int]
    locations: _containers.RepeatedCompositeFieldContainer[Location]
    def __init__(self, locations: _Optional[_Iterable[_Union[Location, _Mapping]]] = ...) -> None: ...

class Location(_message.Message):
    __slots__ = ("status", "latitude", "longitude", "source", "is_approximate")
    STATUS_FIELD_NUMBER: _ClassVar[int]
    LATITUDE_FIELD_NUMBER: _ClassVar[int]
    LONGITUDE_FIELD_NUMBER: _ClassVar[int]
    SOURCE_FIELD_NUMBER: _ClassVar[int]
    IS_APPROXIMATE_FIELD_NUMBER: _ClassVar[int]
    status: Status
    latitude: float
    longitude: float
    source: Source
    is_approximate: bool
    def __init__(self, status: _Optional[_Union[Status, str]] = ..., latitude: _Optional[float] = ..., longitude: _Optional[float] = ..., source: _Optional[_Union[Source, str]] = ..., is_approximate: _Optional[bool] = ...) -> None: ...
