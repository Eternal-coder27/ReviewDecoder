"""Schema contracts that do not need a running database."""

import pytest
from sqlalchemy import ForeignKeyConstraint, Index, UniqueConstraint

from reviewpulse_api.models import Base


@pytest.mark.unit
def test_all_tenant_owned_tables_have_tenant_id() -> None:
    global_tables = {"tenants", "users"}
    assert len(Base.metadata.tables) == 14
    for table in Base.metadata.tables.values():
        if table.name not in global_tables:
            assert "tenant_id" in table.columns


@pytest.mark.unit
def test_theme_links_cannot_cross_tenants() -> None:
    links = Base.metadata.tables["review_themes"]
    scoped_foreign_keys = {
        constraint.name
        for constraint in links.constraints
        if isinstance(constraint, ForeignKeyConstraint)
        and len(constraint.columns) == 2
    }
    assert scoped_foreign_keys == {
        "fk_review_theme_tenant_review", "fk_review_theme_tenant_theme"
    }


@pytest.mark.unit
def test_review_identity_and_theme_link_are_unique() -> None:
    reviews = Base.metadata.tables["reviews"]
    assert any(
        isinstance(index, Index)
        and index.unique
        and {column.name for column in index.columns}
        == {"tenant_id", "source", "external_review_id"}
        for index in reviews.indexes
    )
    links = Base.metadata.tables["review_themes"]
    assert any(
        isinstance(constraint, UniqueConstraint)
        and {column.name for column in constraint.columns}
        == {"tenant_id", "review_id", "theme_id"}
        for constraint in links.constraints
    )
