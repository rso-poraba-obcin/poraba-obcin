from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class ListPopulationRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class ListPopulationResponse(_message.Message):
    __slots__ = ("years",)
    YEARS_FIELD_NUMBER: _ClassVar[int]
    years: _containers.RepeatedCompositeFieldContainer[PopulationYear]
    def __init__(self, years: _Optional[_Iterable[_Union[PopulationYear, _Mapping]]] = ...) -> None: ...

class PopulationYear(_message.Message):
    __slots__ = ("year", "counted_on", "municipalities")
    YEAR_FIELD_NUMBER: _ClassVar[int]
    COUNTED_ON_FIELD_NUMBER: _ClassVar[int]
    MUNICIPALITIES_FIELD_NUMBER: _ClassVar[int]
    year: int
    counted_on: str
    municipalities: _containers.RepeatedCompositeFieldContainer[MunicipalityPopulation]
    def __init__(self, year: _Optional[int] = ..., counted_on: _Optional[str] = ..., municipalities: _Optional[_Iterable[_Union[MunicipalityPopulation, _Mapping]]] = ...) -> None: ...

class MunicipalityPopulation(_message.Message):
    __slots__ = ("sifra", "residents", "area_km2")
    SIFRA_FIELD_NUMBER: _ClassVar[int]
    RESIDENTS_FIELD_NUMBER: _ClassVar[int]
    AREA_KM2_FIELD_NUMBER: _ClassVar[int]
    sifra: str
    residents: int
    area_km2: float
    def __init__(self, sifra: _Optional[str] = ..., residents: _Optional[int] = ..., area_km2: _Optional[float] = ...) -> None: ...
