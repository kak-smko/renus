from __future__ import annotations

import asyncio
import os
from typing import Any, ClassVar

from renus.db.core.adapter import AsyncDatabaseAdapter, MutationResult
from renus.db.core.backup import DEFAULT_PAGE_SIZE, BackupFileWriter, load_rows_pages
from renus.db.mutation.ast import InsertMany, MutationAST
from renus.db.query.ast import QueryAST

from renus.db.sql.compiler import SQLCompiled, SQLCompiler
from renus.db.sql.dialect import SQLDialect
from renus.db.sql.mutation import SQLMutationCompiler
from renus.db.transaction.core import Transaction
from renus.db.core.exceptions import IntegrityError
from renus.util import to_plural_lower



class SQLAdapter(AsyncDatabaseAdapter):

    dialect: SQLDialect
    compiler: SQLCompiler
    mutation_compiler: SQLMutationCompiler

    def compile_query(self, ast: QueryAST) -> SQLCompiled:
        """Compile a query AST into SQL."""
        return self.compiler.compile(ast)

    def compile_mutation(self, ast: MutationAST) -> SQLCompiled:
        """Compile a mutation AST into SQL."""
        return self.mutation_compiler.compile(ast)

    @staticmethod
    def _needs_insert_many_shape_grouping(ast: MutationAST) -> bool:
        if not isinstance(ast, InsertMany) or not ast.records:
            return False
        first_fields = set(ast.records[0])
        if any(set(record) != first_fields for record in ast.records[1:]):
            return True
        meta = getattr(ast.source, "__db_metadata__", None)
        if meta is None or not meta.identity.fields:
            return False
        pk = meta.primary_key_field
        pk_meta = meta.fields.get(pk)
        if pk_meta is None or not pk_meta.database.auto_inc:
            return False
        has_explicit_id = [record.get(pk) is not None for record in ast.records]
        return any(has_explicit_id) and not all(has_explicit_id)

    async def _execute_insert_many_by_shape(self, ast: InsertMany) -> MutationResult:
        """Batch records with matching columns into atomic multi-row inserts."""
        meta = getattr(ast.source, "__db_metadata__", None)
        pk_name = meta.primary_key_field if meta and meta.identity.fields else None
        groups: dict[frozenset[str], list[tuple[int, dict[str, Any]]]] = {}
        for index, record in enumerate(ast.records):
            groups.setdefault(frozenset(record), []).append((index, record))

        generated_ids: list[Any] = [None] * len(ast.records)

        async def insert_groups() -> None:
            for records in groups.values():
                batch = InsertMany(ast.source, [record for _, record in records])
                result = await self.execute_mutation(batch)
                if result.rows_affected != len(records):
                    raise IntegrityError(
                        "Bulk insert did not insert every requested record"
                    )

                returned_ids = (result.generated or {}).get("ids")
                if pk_name:
                    explicit_ids = [record.get(pk_name) for _, record in records]
                    if all(value is not None for value in explicit_ids):
                        returned_ids = explicit_ids
                    elif returned_ids is None and all(
                        value is None for value in explicit_ids
                    ):
                        last_id = getattr(result.last_id, "value", result.last_id)
                        if last_id is not None:
                            pk_meta = meta.fields.get(pk_name)
                            first_id = last_id - len(records) + 1
                            returned_ids = [
                                self.dialect.decode_value(first_id + offset, pk_meta)
                                for offset in range(len(records))
                            ]
                if returned_ids is not None:
                    for (index, _), value in zip(records, returned_ids):
                        generated_ids[index] = value

        if self._in_active_transaction():
            await insert_groups()
        else:
            async with Transaction(self):
                await insert_groups()

        generated = {"ids": generated_ids} if pk_name else None
        return MutationResult(rows_affected=len(ast.records), generated=generated)

    def encode_value(self, value: Any, field_meta: Any = None) -> Any:
        return self.dialect.encode_value(value, field_meta)

    def decode_value(self, value: Any, field_meta: Any = None) -> Any:
        return self.dialect.decode_value(value, field_meta)

    def decode_row(self, row: dict[str, Any], meta: Any = None) -> dict[str, Any]:
        return self.dialect.decode_row(row, meta)

    def _decode_joined_rows(
        self,
        rows: list[Any],
        compiled: SQLCompiled,
    ) -> list[dict[str, Any]]:
        """Turn flattened SQL join rows into nested, repository-ready mappings."""
        if not compiled.joined or not compiled.meta:
            return [self.decode_row(dict(row), compiled.meta) for row in rows]

        root_meta = compiled.meta
        root_pk = root_meta.get_field(root_meta.primary_key_field)
        root_column = root_pk.column_name if root_pk else root_meta.primary_key_field
        projection_paths = getattr(compiled, "projection_paths", ())
        projected_relationships = tuple(
            dict.fromkeys(
                path.parts[0]
                for path in projection_paths
                if path.model is root_meta.model
                and path.parts
                and path.parts[0] in root_meta.relationships
            )
        )
        projected_relationship_names = set(projected_relationships)
        grouped: dict[Any, dict[str, Any]] = {}
        child_keys: dict[tuple[Any, tuple[str, ...]], set[Any]] = {}

        for raw in rows:
            row = dict(raw)
            root_data = {
                key: value
                for key, value in row.items()
                if not key.startswith("__renus_joined__")
                and key != "__renus_root_pk"
            }
            root = self.decode_row(root_data, root_meta)
            root_id = row.get("__renus_root_pk")
            if root_id is None:
                root_id = root.get(root_meta.primary_key_field, root.get(root_column))
            if root_id not in grouped:
                grouped[root_id] = root
            root = grouped[root_id]

            for spec in compiled.joined:
                target_meta = spec["meta"]
                prefix = spec["prefix"]

                child_data = {
                    key.removeprefix(f"__renus_joined__{prefix}__"): value
                    for key, value in row.items()
                    if key.startswith(f"__renus_joined__{prefix}__")
                    and "__" not in key.removeprefix(f"__renus_joined__{prefix}__")
                }
                if not child_data or not any(value is not None for value in child_data.values()):
                    continue
                child = self.decode_row(child_data, target_meta)
                if child.get(target_meta.primary_key_field) is None:
                    continue
                child_id = child.get(target_meta.primary_key_field)
                parent = root
                if len(spec["path"]) > 1:
                    parent = self._joined_parent(
                        root,
                        spec["path"][:-1],
                        row,
                        compiled.joined,
                    )
                    if parent is None:
                        continue
                if spec["collection"]:
                    dedupe_key = (root_id, spec["path"])
                    seen = child_keys.setdefault(dedupe_key, set())
                    if child_id in seen:
                        continue
                    seen.add(child_id)
                self._put_joined_value(
                    parent,
                    (spec["path"][-1],),
                    child,
                    spec["collection"],
                )

        result = list(grouped.values())
        if projection_paths:
            for root in result:
                for name in projected_relationship_names:
                    root.setdefault(
                        name,
                        [] if root_meta.relationships[name].is_collection else None,
                    )
        start = compiled.root_offset or 0
        end = start + compiled.root_limit if compiled.root_limit is not None else None
        return result[start:end]

    @staticmethod
    def _joined_parent(
        root: dict[str, Any],
        path: tuple[str, ...],
        row: dict[str, Any],
        specs: tuple[dict[str, Any], ...],
    ) -> dict[str, Any] | None:
        """Find a joined child mapping that owns a nested joined relation."""
        parent = root
        for depth, name in enumerate(path):
            spec = next((item for item in specs if item["path"] == path[: depth + 1]), None)
            if spec is None:
                return None
            values = parent.get(name, [])
            if not isinstance(values, list):
                values = [values] if isinstance(values, dict) else []
            target_meta = spec.get("meta")
            if target_meta is None:
                return None
            prefix = spec["prefix"]
            key_name = target_meta.primary_key_field
            raw_key = row.get(f"__renus_joined__{prefix}__{key_name}")
            candidate = next(
                (item for item in values if isinstance(item, dict) and item.get(key_name) == raw_key),
                None,
            )
            if candidate is None:
                return None
            parent = candidate
        return parent

    @staticmethod
    def _put_joined_value(
        root: dict[str, Any],
        path: tuple[str, ...],
        value: Any,
        collection: bool,
    ) -> None:
        parent = root
        for part in path[:-1]:
            nested = parent.get(part)
            if not isinstance(nested, dict):
                nested = {}
                parent[part] = nested
            parent = nested
        name = path[-1]
        if collection:
            parent.setdefault(name, []).append(value)
        else:
            parent.setdefault(name, value)


    _ddl_if_not_exists: ClassVar[str] = "IF NOT EXISTS"

    _index_if_not_exists: ClassVar[str] = "IF NOT EXISTS"

    _table_options: ClassVar[str] = ""

    async def _open_schema_session(self) -> Any:
        raise NotImplementedError

    async def _execute_ddl(self, sql: str) -> None:
        raise NotImplementedError

    async def _execute_index_ddl(self, sql: str) -> None:
        await self._execute_ddl(sql)

    async def _commit_schema(self) -> None:
        raise NotImplementedError

    async def _close_schema_session(self) -> None:
        raise NotImplementedError

    def _main_table_sql(self, meta: Any) -> str:
        quoted_table = self.dialect.quote(meta.table)
        col_defs: list[str] = []

        for fmeta in meta.fields.values():
            col_name = self.dialect.quote(fmeta.column_name)
            type_def = self.dialect.type_to_sql(fmeta)

            if "PRIMARY KEY" in type_def:
                col_defs.append(f"{col_name} {type_def}")
                continue

            pk_constraint = " PRIMARY KEY" if fmeta.primary_key else ""
            null_constraint = " NULL" if fmeta.nullable else " NOT NULL"
            unique_constraint = " UNIQUE" if fmeta.unique else ""
            default_constraint = self.dialect.column_default_sql(fmeta, type_def)

            col_defs.append(
                f"{col_name} {type_def}{pk_constraint}{null_constraint}"
                f"{unique_constraint}{default_constraint}"
            )

        for fmeta in meta.fields.values():
            if fmeta.foreign_key and "." in fmeta.foreign_key:
                ref_table, ref_col = fmeta.foreign_key.split(".", 1)
                col_defs.append(
                    f"FOREIGN KEY ({self.dialect.quote(fmeta.column_name)}) "
                    f"REFERENCES {self.dialect.quote(ref_table)}({self.dialect.quote(ref_col)})"
                )

        return (
            f"CREATE TABLE {self._ddl_if_not_exists} {quoted_table} "
            f"({', '.join(col_defs)}){self._table_options};"
        )

    def _index_sql(self, meta: Any, idx: Any) -> str:
        quoted_table = self.dialect.quote(meta.table)
        unique_str = "UNIQUE " if idx.unique else ""
        idx_name = idx.name or f"idx_{meta.table}_{'_'.join(idx.fields)}"
        quoted_cols = ", ".join(
            self.dialect.index_field_sql(field) for field in idx.fields
        )
        return (
            f"CREATE {unique_str}INDEX {self._index_if_not_exists} "
            f"{self.dialect.quote(idx_name)} ON {quoted_table} ({quoted_cols});"
        )


    def _junction_table_sql(self, meta: Any, rel: Any, target_meta: Any | None = None) -> str:
        """Return DDL for a many-to-many junction (``through``) table."""
        through_table = rel.through
        if not through_table:
            raise ValueError("ManyToMany relationship requires a 'through' table")

        if target_meta is None:
            target_cls = rel.target if isinstance(rel.target, type) else rel.resolve_target()
            target_meta = getattr(target_cls, "__db_metadata__", None)
        if target_meta is None:
            raise ValueError(
                f"ManyToMany relationship targets a model without metadata"
            )

        quoted_table = self.dialect.quote(through_table)
        parent_table = self.dialect.quote(meta.table)
        parent_pk = self.dialect.quote(meta.primary_key_field)
        target_table = self.dialect.quote(target_meta.table)
        target_pk = self.dialect.quote(target_meta.primary_key_field)

        parent_pk_type = "INTEGER"
        pk_fmeta = meta.fields.get(meta.primary_key_field)
        if pk_fmeta is not None:
            parent_pk_type = self.dialect.type_to_sql(pk_fmeta).split()[0]

        target_pk_type = "INTEGER"
        tk_fmeta = target_meta.fields.get(target_meta.primary_key_field)
        if tk_fmeta is not None:
            target_pk_type = self.dialect.type_to_sql(tk_fmeta).split()[0]

        local_col = self.dialect.quote(rel.local_key or f"{to_plural_lower(meta.table)}_id")
        foreign_col = self.dialect.quote(
            rel.foreign_key or f"{to_plural_lower(target_meta.table)}_id"
        )

        cols = [
            f"{local_col} {parent_pk_type} NOT NULL",
            f"{foreign_col} {target_pk_type} NOT NULL",
            f"PRIMARY KEY ({local_col}, {foreign_col})",
            f"FOREIGN KEY ({local_col}) REFERENCES {parent_table}({parent_pk}) ON DELETE CASCADE",
            f"FOREIGN KEY ({foreign_col}) REFERENCES {target_table}({target_pk}) ON DELETE CASCADE",
        ]
        return (
            f"CREATE TABLE {self._ddl_if_not_exists} {quoted_table} "
            f"({', '.join(cols)}){self._table_options};"
        )


    async def create_schema(self, models: Any) -> None:
        """Create tables, indexes, and relationship tables for the given models."""
        await self._open_schema_session()
        try:
            model_list = list(models)

            for model in model_list:
                meta = getattr(model, "__db_metadata__", None)
                if not meta:
                    continue
                await self._execute_ddl(self._main_table_sql(meta))
                for idx in (*meta.indexes, *meta.embedded_indexes()):
                    if idx.unique and len(idx.fields) == 1:
                        field_meta = meta.get_field(idx.fields[0])
                        if field_meta is not None and field_meta.unique:
                            continue
                    await self._execute_index_ddl(self._index_sql(meta, idx))


            created_tables = {
                getattr(model, "__db_metadata__", None).table
                for model in model_list
                if getattr(model, "__db_metadata__", None) is not None
            }
            model_registry: dict[str, Any] = {
                model.__name__: model
                for model in model_list
                if getattr(model, "__db_metadata__", None) is not None
            }

            for model in model_list:
                meta = getattr(model, "__db_metadata__", None)
                if not meta:
                    continue
                for rel_name, rel in meta.relationships.items():
                    if rel.kind.value != "many_to_many" or not rel.through:
                        continue
                    if isinstance(rel.target, type):
                        target_meta = getattr(rel.target, "__db_metadata__", None)
                    else:
                        target_cls = model_registry.get(rel.target)
                        target_meta = (
                            getattr(target_cls, "__db_metadata__", None)
                            if target_cls is not None
                            else None
                        )
                    if target_meta is not None and target_meta.table in created_tables:
                        await self._execute_ddl(
                            self._junction_table_sql(meta, rel, target_meta)
                        )

            await self._commit_schema()
        finally:
            await self._close_schema_session()

    async def ensure_migration_schema(
        self,
        table_name: str = "_db_migrations",
    ) -> None:
        """Ensure the migration bookkeeping table exists."""
        quoted_table = self.dialect.quote(table_name)
        dialect_name = getattr(self.dialect, "__class__", type(self.dialect)).__name__.lower()
        if "mysql" in dialect_name:
            sql = (
                f"CREATE TABLE IF NOT EXISTS {quoted_table} ("
                f"`version` VARCHAR(255) PRIMARY KEY, "
                f"`name` VARCHAR(255) NOT NULL, "
                f"`applied_at` VARCHAR(64) NOT NULL, "
                f"`checksum` VARCHAR(64) NOT NULL"
                f");"
            )
        else:
            sql = (
                f"CREATE TABLE IF NOT EXISTS {quoted_table} ("
                f'"version" TEXT PRIMARY KEY, '
                f'"name" TEXT NOT NULL, '
                f'"applied_at" TEXT NOT NULL, '
                f'"checksum" TEXT NOT NULL'
                f");"
            )
        await self.execute_mutation(SQLCompiled(sql, ()))

    async def get_applied_migrations(
        self,
        table_name: str = "_db_migrations",
    ) -> list[dict[str, Any]]:
        """Return all applied migration records in version order."""
        await self.ensure_migration_schema(table_name)
        quoted_table = self.dialect.quote(table_name)
        quoted_version = self.dialect.quote("version")
        sql = f"SELECT * FROM {quoted_table} ORDER BY {quoted_version} ASC;"
        return await self.execute_query(SQLCompiled(sql, ()))

    async def record_migration(
        self,
        version: str,
        name: str,
        checksum: str,
        applied_at: str,
        table_name: str = "_db_migrations",
    ) -> None:
        """Store a migration record with its version, name, and checksum."""
        await self.ensure_migration_schema(table_name)
        quoted_table = self.dialect.quote(table_name)
        p = self.dialect.placeholder
        sql = (
            f"INSERT INTO {quoted_table} "
            f"({self.dialect.quote('version')}, {self.dialect.quote('name')}, "
            f"{self.dialect.quote('applied_at')}, {self.dialect.quote('checksum')}) "
            f"VALUES ({p}, {p}, {p}, {p});"
        )
        await self.execute_mutation(
            SQLCompiled(sql, (version, name, applied_at, checksum))
        )

    async def remove_migration(
        self,
        version: str,
        table_name: str = "_db_migrations",
    ) -> None:
        """Delete an applied migration record by version."""
        await self.ensure_migration_schema(table_name)
        quoted_table = self.dialect.quote(table_name)
        p = self.dialect.placeholder
        sql = f"DELETE FROM {quoted_table} WHERE {self.dialect.quote('version')} = {p};"
        await self.execute_mutation(SQLCompiled(sql, (version,)))

    async def create_table(
        self,
        name: str,
        columns: Any,
        if_not_exists: bool = True,
    ) -> None:
        """Create a table from the given name and column definitions."""
        ddl = self.dialect.create_table_sql(name, columns, if_not_exists=if_not_exists)
        await self.execute_mutation(SQLCompiled(ddl, ()))

    async def drop_table(
        self,
        name: str,
        if_exists: bool = True,
    ) -> None:
        """Drop a table by name."""
        ddl = self.dialect.drop_table_sql(name, if_exists=if_exists)
        await self.execute_mutation(SQLCompiled(ddl, ()))

    async def add_column(
        self,
        table: str,
        column: Any,
    ) -> None:
        """Add a column to a table."""
        ddl = self.dialect.add_column_sql(table, column)
        await self.execute_mutation(SQLCompiled(ddl, ()))

    async def drop_column(
        self,
        table: str,
        column_name: str,
    ) -> None:
        """Drop a column from a table."""
        ddl = self.dialect.drop_column_sql(table, column_name)
        await self.execute_mutation(SQLCompiled(ddl, ()))

    async def rename_column(
        self,
        table: str,
        old_name: str,
        new_name: str,
    ) -> None:
        """Rename a column on a table."""
        ddl = self.dialect.rename_column_sql(table, old_name, new_name)
        await self.execute_mutation(SQLCompiled(ddl, ()))

    async def rename_table(
        self,
        old_name: str,
        new_name: str,
    ) -> None:
        """Rename a table."""
        ddl = self.dialect.rename_table_sql(old_name, new_name)
        await self.execute_mutation(SQLCompiled(ddl, ()))

    async def create_index(
        self,
        table: str,
        fields: tuple[str, ...] | list[str],
        unique: bool = False,
        name: str | None = None,
    ) -> None:
        """Create an index on the given table and fields."""
        idx_name = name or f"idx_{table}_{'_'.join(fields)}"
        ddl = self.dialect.create_index_sql(table, idx_name, fields, unique)
        await self.execute_mutation(SQLCompiled(ddl, ()))

    async def drop_index(
        self,
        table: str,
        name: str,
    ) -> None:
        """Drop an index by name."""
        ddl = self.dialect.drop_index_sql(table, name)
        await self.execute_mutation(SQLCompiled(ddl, ()))

    async def tables(self) -> list[str]:
        """Return the names of all user tables in the database."""
        excluded = {"_db_migrations"}
        sql = (
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY name;"
        )
        rows = list(await self.execute_query(SQLCompiled(sql, ())))
        return [str(r["name"]) for r in rows if str(r["name"]) not in excluded]

    async def backup(
        self,
        path: str = "./db",
        tables: list[str] | None = None,
        page_size: int | None = None,
    ) -> dict[str, int]:
        """Back up tables to JSON files and return row counts per table."""
        page_size = page_size or DEFAULT_PAGE_SIZE
        target_tables = tables if tables is not None else await self.tables()
        os.makedirs(path, exist_ok=True)
        counts: dict[str, int] = {}

        for table in target_tables:
            quoted = self.dialect.quote(table)
            file_path = os.path.join(path, f"{table}.json")
            total = 0
            offset = 0

            def _open_writer(file_path: str = file_path):
                return open(file_path, "w", encoding="utf-8")

            with await asyncio.to_thread(_open_writer) as raw:

                writer = BackupFileWriter(raw)
                while True:
                    sql = f"SELECT * FROM {quoted} LIMIT {page_size} OFFSET {offset};"
                    rows = list(await self.execute_query(SQLCompiled(sql, ())))
                    if not rows:
                        break
                    writer.write_rows(rows)
                    total += len(rows)
                    if len(rows) < page_size:
                        break
                    offset += page_size
                writer.finish()

            counts[table] = total

        return counts

    async def restore(
        self,
        path: str = "./db",
        tables: list[str] | None = None,
        drop_existing: bool = True,
        chunk_size: int | None = None,
    ) -> dict[str, int]:
        """Restore tables from JSON backups and return rows inserted per table."""
        chunk_size = chunk_size or DEFAULT_PAGE_SIZE
        if tables is None:
            if not os.path.isdir(path):
                return {}
            tables = [
                f[:-5]
                for f in sorted(os.listdir(path))
                if f.endswith(".json") and f != "_db_migrations.json"
            ]

        counts: dict[str, int] = {}
        for table in tables:
            file_path = os.path.join(path, f"{table}.json")
            if not os.path.exists(file_path):
                continue

            if drop_existing:
                quoted_table = self.dialect.quote(table)
                await self.execute_mutation(SQLCompiled(f"DELETE FROM {quoted_table};", ()))

            restored = 0

            def _open_dump(file_path: str = file_path):
                return open(file_path, "r", encoding="utf-8")

            with await asyncio.to_thread(_open_dump) as raw:
                for page in load_rows_pages(raw, batch_size=chunk_size):
                    for record in page:
                        if not record:
                            continue
                        columns = list(record.keys())
                        quoted_cols = ", ".join(self.dialect.quote(c) for c in columns)
                        placeholders = self.dialect.placeholders(len(columns))
                        params = tuple(
                            self.dialect.encode_value(record[c]) for c in columns
                        )
                        sql = (
                            f"INSERT INTO {self.dialect.quote(table)} ({quoted_cols}) "
                            f"VALUES ({placeholders});"
                        )
                        await self.execute_mutation(SQLCompiled(sql, params))
                        restored += 1
            counts[table] = restored

        return counts
