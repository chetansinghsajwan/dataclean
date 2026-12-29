"""Command line interface for dataclean."""

from typing import Annotated

import typer

import dataclean

from . import logs

app = typer.Typer()


@app.callback()
def _callback() -> None:
    """dataclean: automatic data cleaning."""


def parse_mapping(value: str) -> tuple[str, str]:
    """Split a ``KEY=VALUE`` option into its two parts, rejecting values without ``=``.

    Example:
        >>> parse_mapping(value="email=EmailCleaner")
        ('email', 'EmailCleaner')
        >>> parse_mapping(value="a=b=c")
        ('a', 'b=c')
    """
    try:
        key, value = value.split("=", 1)
    except ValueError as e:
        raise typer.BadParameter("Expected KEY=VALUE") from e

    return key, value


@app.command()
def clean(
    paths: Annotated[
        list[str],
        typer.Argument(
            help="Path pattern(s) to expand via the catalog (e.g. glob wildcards, or a regex written re:<regex>)."
        ),
    ],
    write_path: Annotated[
        str,
        typer.Argument(
            help="Template path each expanded path is mapped onto for writing the cleaned result."
        ),
    ],
    catalog: Annotated[
        str | None,
        typer.Option(
            help=(
                "Name of the catalog to use (e.g. 'pandas'). If not given, "
                "resolved from the environment."
            )
        ),
    ] = None,
    clean_cols: Annotated[
        bool,
        typer.Option(help="Whether to clean column values via the cleaning pipeline."),
    ] = True,
    auto_rename_cols: Annotated[
        bool, typer.Option(help="Whether to auto-rename columns to a consistent case.")
    ] = True,
    rename_col: Annotated[
        list[str] | None,
        typer.Option(
            help="Explicit column rename(s), as OLD_NAME=NEW_NAME. Repeatable."
        ),
    ] = None,
    ignore_col: Annotated[
        list[str] | None,
        typer.Option(help="Column(s) to exclude from cleaning. Repeatable."),
    ] = None,
    col: Annotated[
        list[str] | None,
        typer.Option(
            help=(
                "Use a cleaner for a column, as COLUMN=CLEANER "
                "(e.g. 'email=EmailCleaner'). Repeatable."
            )
        ),
    ] = None,
    inplace: Annotated[
        bool | None, typer.Option(help="Whether to clean dataframes in place.")
    ] = None,
    cleaners: Annotated[
        list[str] | None,
        typer.Option(
            help="Restrict cleaning to these cleaner name(s) (e.g. 'EmailCleaner'). Repeatable."
        ),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option(
            help="Expand and map paths, but skip reading, cleaning, and writing."
        ),
    ] = False,
    keep_original: Annotated[
        bool,
        typer.Option(
            help="Keep the raw values of cleaned columns as COLUMN<suffix> copies."
        ),
    ] = False,
    original_suffix: Annotated[
        str, typer.Option(help="Suffix of the retained original columns.")
    ] = "_uncleaned",
    clean_original_cols: Annotated[
        bool,
        typer.Option(
            help="Name the retained originals after the cleaned column names, "
            "instead of the uncleaned ones."
        ),
    ] = False,
    scd_key: Annotated[
        list[str] | None,
        typer.Option(
            help="Key column of an SCD 2 table; repeat for several. Turns on "
            "incremental cleaning of new and closed versions."
        ),
    ] = None,
    scd_active: Annotated[
        str, typer.Option(help="SCD 2 column that is true on current rows.")
    ] = "scd_active",
    scd_from: Annotated[
        str, typer.Option(help="SCD 2 effective-from column.")
    ] = "scd_from",
    scd_to: Annotated[str, typer.Option(help="SCD 2 effective-to column.")] = "scd_to",
    log: Annotated[
        logs.LevelNames, typer.Option(help="Log level.")
    ] = logs.defaultLevel,
):
    """Clean the data."""

    logs.setup_logging(log)

    use_global_config: bool = True
    parsed_rename_col_map = (
        dict(parse_mapping(x) for x in rename_col) if rename_col else {}
    )

    parsed_col_map = dict(parse_mapping(x) for x in col) if col else {}

    scd = (
        dataclean.Scd2(
            key_cols=tuple(scd_key),
            active_col=scd_active,
            from_col=scd_from,
            to_col=scd_to,
        )
        if scd_key
        else None
    )

    dataclean.clean_paths(
        paths=paths,
        write_path=write_path,
        catalog=catalog,
        clean_cols=clean_cols,
        rename_cols=auto_rename_cols,
        rename_col_map=parsed_rename_col_map,
        ignore_cols=ignore_col,
        inplace=inplace,
        use_global_config=use_global_config,
        cleaners=cleaners,
        dry_run=dry_run,
        keep_original=keep_original,
        original_suffix=original_suffix,
        column_cleaners=parsed_col_map,
        scd=scd,
        clean_original_cols=clean_original_cols,
    )


def main():
    """Console script entry point."""
    app()


if __name__ == "__main__":
    main()
