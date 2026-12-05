from typing import Annotated

from fastapi import Query

PageSize = Annotated[int, Query(ge=1, le=500)]
