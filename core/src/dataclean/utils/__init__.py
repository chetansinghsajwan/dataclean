"""Miscellaneous internal utility helpers (debug logging, path mapping, text case)."""

from .debug import _log_args
from .emoji import remove_emoji
from .identifiers import looks_like_id_name
from .invisible import remove_invisible, replace_control_chars
from .lookalikes import (
    looks_like_code,
    looks_like_junk,
    looks_like_link,
    looks_like_path,
)
from .markup import html_hrefs, plain_text, strip_html
from .null_tokens import (
    COMMON_NULL_TOKENS,
    TEXT_NULL_TOKENS,
    is_null_token,
    null_token_set,
)
from .paths import file_extension, map_path, map_paths
from .patterns import expand_local_paths
from .postcodes import format_postcode
from .titlecase import title_case
from .trace import TRACE, log_trace
from .words import ends_with_words, has_words, split_words, starts_with_words
