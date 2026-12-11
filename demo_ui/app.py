#!/usr/bin/env python3
"""Interactive before/after demo for the Tamin drug normalization pipeline."""

import json
import re
import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st

DEMO_DIR = Path(__file__).resolve().parent
DB_PATH = DEMO_DIR / "demo.db"

ORIGINAL_ROWS = "59,368"
ROWS_LOST = "0"
UNIFIED_CONCEPTS = "26,231"

CATEGORY_BADGES = {
    "drug": "🟢 Drug",
    "supplement": "🔵 Supplement",
    "cosmetic": "🟣 Cosmetic",
    "device": "🟠 Device",
    "cleaning_product": "🔴 Cleaning product",
    "food": "🟡 Food",
}

NON_BRAND_BRACKET_TOKENS = {"IU", "PFU"}

st.set_page_config(
    page_title="Tamin Before & After",
    page_icon="💊",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    .block-container {padding-top: 1.2rem; padding-bottom: 2rem;}
    h1 {letter-spacing: -0.02em;}
    div[data-testid="stMetric"] {
        background: #f8fafc;
        border: 1px solid #e2e8f0;
        border-radius: 0.8rem;
        padding: 0.8rem 1rem;
    }
    div[data-testid="stMetricLabel"] {font-weight: 600;}
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data(show_spinner=False)
def load_tables():
    if not DB_PATH.exists():
        raise FileNotFoundError(
            "demo.db was not found. Run `python generate_demo_db.py` inside demo_ui first."
        )
    with sqlite3.connect(DB_PATH) as connection:
        old = pd.read_sql_query("SELECT * FROM old_tamin_raw", connection)
        master = pd.read_sql_query("SELECT * FROM new_master", connection)
        mapping = pd.read_sql_query("SELECT * FROM new_mapping", connection)
    return old, master, mapping


@st.cache_data(show_spinner=False)
def build_old_options(old):
    names = old["raw_tamin_name"].dropna().astype(str)
    names = names[names.str.strip() != ""]
    return sorted(names.unique().tolist())


@st.cache_data(show_spinner=False)
def build_parent_lookup(mapping):
    if "parent_concept_id" not in mapping.columns:
        return {
            str(canonical_id): str(canonical_id)
            for canonical_id in mapping["canonical_id"].dropna().unique()
        }

    lookup = {}
    for canonical_id, parent_id in zip(
        mapping["canonical_id"], mapping["parent_concept_id"]
    ):
        canonical_id = str(canonical_id)
        parent_id = str(parent_id).strip()
        if canonical_id not in lookup or (not lookup[canonical_id] and parent_id):
            lookup[canonical_id] = parent_id or canonical_id
    return lookup


def strength_regex(strength):
    text = str(strength).strip()
    if not text:
        return None

    parts = []
    for character in text:
        if character.isalpha():
            parts.append(r"\s*" + re.escape(character))
        elif character.isspace():
            parts.append(r"\s*")
        else:
            parts.append(re.escape(character))
    return "".join(parts)


def extract_strength_label(preferred_name, strength):
    pattern = strength_regex(strength)
    if pattern:
        match = re.search(pattern, str(preferred_name), flags=re.IGNORECASE)
        if match:
            return re.sub(r"\s+", " ", match.group(0)).strip()
    return str(strength).strip()


def base_name_without_strength(preferred_name, strength):
    pattern = strength_regex(strength)
    name = str(preferred_name)
    if pattern:
        name = re.sub(pattern, " ", name, count=1, flags=re.IGNORECASE)
    name = re.sub(r"\s+", " ", name).strip()
    return name or str(preferred_name)


def selectbox_index(options, value):
    if value is None:
        return None
    try:
        return options.index(value)
    except ValueError:
        return None


def extract_brand(raw_name):
    match = re.search(r"\[([^\]]+)\]", str(raw_name))
    return match.group(1).strip().title() if match else "Generic"


def brands_from_aliases(aliases):
    try:
        alias_list = json.loads(aliases or "[]")
    except (TypeError, json.JSONDecodeError):
        alias_list = [str(aliases)]

    brands = set()
    for alias in alias_list:
        for brand in re.findall(r"\[([^\]]+)\]", str(alias)):
            brand = brand.strip().upper()
            if brand and brand not in NON_BRAND_BRACKET_TOKENS:
                brands.add(brand)
    return brands


def find_matching_brand(brands, query):
    query_folded = query.casefold()

    exact = sorted(brand for brand in brands if brand.casefold() == query_folded)
    if exact:
        return exact[0]

    starts_with = sorted(
        brand for brand in brands if brand.casefold().startswith(query_folded)
    )
    if len(starts_with) == 1:
        return starts_with[0]

    contains = sorted(brand for brand in brands if query_folded in brand.casefold())
    if len(contains) == 1:
        return contains[0]

    return None


def matches_all_tokens(text_series, tokens):
    mask = pd.Series(True, index=text_series.index)
    for token in tokens:
        mask = mask & text_series.str.contains(
            token, case=False, na=False, regex=False
        )
    return mask


def extract_strength(raw_name):
    match = re.search(
        r"(\d+(?:\.\d+)?\s*(?:mg|g|ml|mcg|kg|iu|%|l)\b)",
        str(raw_name),
        flags=re.IGNORECASE,
    )
    return match.group(1) if match else "—"


def category_badge(category):
    return CATEGORY_BADGES.get(str(category).strip().lower(), "⚪ Unknown")


def render_old(old, old_options, key_prefix, compact=False, default_value=None):
    if compact:
        st.subheader("Old System (Raw Excel Data)")
    else:
        st.title("Old Tamin System (Raw Excel Data)")
        st.caption(
            "Search the full 59,368-row raw source. Raw brand names and brackets "
            "appear exactly as they do in the source data."
        )

    selected = st.selectbox(
        "Search raw Tamin rows",
        options=old_options,
        index=selectbox_index(old_options, default_value),
        key=f"{key_prefix}_old_search",
        placeholder="Type to instantly filter raw names...",
    )
    st.markdown("<br>", unsafe_allow_html=True)

    if selected is None:
        st.info("Start typing a raw Tamin name to search.")
        return

    results = old[old["raw_tamin_name"] == selected]
    if results.empty:
        st.info("No raw rows found.")
        return

    st.error(
        f"Selected raw name matches {len(results)} Tamin row(s). "
        "The same product may still be split across brands, strengths, or casing."
    )
    st.dataframe(
        results[["tamin_wsSrvCode", "raw_tamin_name", "gSrvCode", "category"]],
        hide_index=True,
        use_container_width=True,
    )

    upper_name = selected.upper()
    if "ACDIN" in upper_name:
        st.warning(
            "Case-sensitivity bug: `15 G` and `15 g` appear as separate rows "
            "even though they are the same product."
        )
    if "BLEACH" in upper_name:
        st.warning(
            "Cleaning products are sitting inside the drug list and are searchable "
            "alongside medicines."
        )


def render_new(
    master,
    mapping,
    old,
    key_prefix,
    compact=False,
    default_query="",
):
    if compact:
        st.subheader("New System (Unified Catalog)")
    else:
        st.title("New Unified Catalog (Doctor Search)")
        st.caption(
            "Search the full 26,231-concept catalog by drug, brand, or alias. "
            "Results always display the clean preferred name."
        )

    query = st.text_input(
        "Search unified catalog by drug, brand, or alias",
        value=default_query,
        key=f"{key_prefix}_new_search",
        placeholder="e.g., Zytiga, ACDIN, ABIRATERONE",
    ).strip()
    st.caption("Results update when you press Enter.")
    st.markdown("<br>", unsafe_allow_html=True)

    if not query:
        st.info("Type a drug, brand, or alias and press Enter to search.")
        return

    searchable = master[master["is_searchable"].astype(str).str.upper() == "TRUE"]
    tokens = query.split()
    name_match = matches_all_tokens(searchable["preferred_name"], tokens)
    alias_match = matches_all_tokens(searchable["aliases"], tokens)
    results = searchable[name_match | alias_match]

    if results.empty:
        st.info("No drugs found.")
        return

    parent_lookup = build_parent_lookup(mapping)
    results = results.copy()
    results["parent_concept_id"] = (
        results["canonical_id"].map(parent_lookup).fillna(results["canonical_id"])
    )

    concept_count = results["parent_concept_id"].nunique()
    strength_count = len(results)
    concept_word = "concept" if concept_count == 1 else "concepts"
    strength_word = "strength" if strength_count == 1 else "strengths"

    global_brands = set()
    for aliases in results["aliases"]:
        global_brands.update(brands_from_aliases(aliases))
    summary_brand = find_matching_brand(global_brands, query)
    summary_query = summary_brand.title() if summary_brand else query

    st.success(
        f"Search for '{summary_query}' returned {concept_count} unified "
        f"{concept_word} ({strength_count} {strength_word})."
    )

    for parent_id, group in results.groupby("parent_concept_id", sort=False):
        group_rows = group.to_dict("records")
        representative = next(
            (
                row
                for row in group_rows
                if row["canonical_id"] == parent_id
            ),
            group_rows[0],
        )
        base_name = base_name_without_strength(
            representative["preferred_name"], representative["strength"]
        )

        group_brands = set()
        for row in group_rows:
            group_brands.update(brands_from_aliases(row.get("aliases", "[]")))
        matched_brand = find_matching_brand(group_brands, query)
        card_title = base_name
        if matched_brand:
            card_title = f"{base_name} ({matched_brand.title()})"

        with st.container(border=True):
            st.markdown(f"### {card_title}")

            strength_options = {}
            for row in group_rows:
                label = extract_strength_label(row["preferred_name"], row["strength"])
                if label in strength_options:
                    label = f"{label} ({row['canonical_id']})"
                strength_options[label] = row

            selected_strength = st.radio(
                "Strength",
                options=list(strength_options),
                key=f"{key_prefix}_strength_{parent_id}",
                horizontal=True,
            )
            selected_row = strength_options[selected_strength]
            canonical_id = selected_row["canonical_id"]
            badge = category_badge(selected_row["category"])

            st.success(f"Canonical ID: `{canonical_id}`")
            st.caption(f"{selected_row['preferred_name']} · {badge}")

            mapped_codes = mapping.loc[
                mapping["canonical_id"] == canonical_id, "tamin_wsSrvCode"
            ].tolist()
            raw = old[old["tamin_wsSrvCode"].isin(mapped_codes)].copy()
            raw["brand"] = raw["raw_tamin_name"].map(extract_brand)
            raw["strength"] = raw["raw_tamin_name"].map(extract_strength)

            with st.expander("Show Available Strengths & Brands"):
                if raw.empty:
                    st.caption("No mapped Tamin codes found.")
                    continue
                brands = sorted(
                    {brand for brand in raw["brand"].tolist() if brand != "Generic"}
                )
                strengths = sorted(
                    {
                        strength
                        for strength in raw["strength"].tolist()
                        if strength != "—"
                    }
                )
                st.markdown(
                    f"**Brands:** {', '.join(brands) if brands else 'Generic only'}"
                )
                st.markdown(
                    f"**Strengths:** {', '.join(strengths) if strengths else 'Not parsed'}"
                )

                raw["_name_key"] = raw["raw_tamin_name"].str.casefold()
                grouped_raw = (
                    raw.groupby(
                        ["_name_key", "brand"],
                        as_index=False,
                        dropna=False,
                    )
                    .agg(
                        raw_tamin_name=("raw_tamin_name", "first"),
                        strength=("strength", "first"),
                        tamin_wsSrvCode=(
                            "tamin_wsSrvCode",
                            lambda codes: ", ".join(
                                dict.fromkeys(str(code) for code in codes)
                            ),
                        ),
                    )
                    .rename(columns={"tamin_wsSrvCode": "tamin_wsSrvCode(s)"})
                )
                selected_brand = matched_brand.title() if matched_brand else None
                grouped_raw["_brand_priority"] = grouped_raw["brand"].map(
                    lambda brand: (
                        0
                        if selected_brand is not None and brand == selected_brand
                        else 1
                        if brand == "Generic"
                        else 2
                    )
                )
                grouped_raw = grouped_raw.sort_values(
                    ["_brand_priority", "brand", "raw_tamin_name"]
                ).drop(columns=["_brand_priority", "_name_key"])

                st.dataframe(
                    grouped_raw[
                        [
                            "tamin_wsSrvCode(s)",
                            "raw_tamin_name",
                            "brand",
                            "strength",
                        ]
                    ],
                    hide_index=True,
                    use_container_width=True,
                )


def main():
    st.sidebar.title("Tamin Pipeline Demo")
    mode = st.sidebar.radio(
        "Choose a system",
        ["Old System", "New System", "Side-by-Side"],
        index=0,
    )
    st.sidebar.markdown("---")
    st.sidebar.caption(
        "Full dataset: 59,368 raw Tamin rows, 43,391 mappings, and 26,231 "
        "unified concepts."
    )
    st.sidebar.caption(
        "The Old System autocompletes raw names. The New System searches clean "
        "names and brand aliases when you press Enter."
    )
    st.sidebar.caption(
        "Run `python generate_demo_db.py` from `demo_ui/` to rebuild the database."
    )

    try:
        old, master, mapping = load_tables()
    except FileNotFoundError as exc:
        st.error(str(exc))
        st.stop()

    old_options = build_old_options(old)
    old_default = "ABIRATERONE ACETATE 250 mg TABLET ORAL [ZYTIGA]"

    st.markdown("## Data Unification: Before vs After")
    metric_left, metric_middle, metric_right = st.columns(3)
    metric_left.metric("Original Rows", ORIGINAL_ROWS, "source Tamin rows")
    metric_middle.metric("Rows Lost", ROWS_LOST, "zero data loss")
    metric_right.metric("Unified Concepts", UNIFIED_CONCEPTS, "from 43,391 processed")
    st.caption(
        f"{ORIGINAL_ROWS} Original Rows · {ROWS_LOST} Rows Lost · "
        f"{UNIFIED_CONCEPTS} Unified Concepts"
    )
    st.divider()

    if mode == "Old System":
        render_old(old, old_options, "single")
    elif mode == "New System":
        render_new(master, mapping, old, "single")
    else:
        left, right = st.columns(2)
        with left:
            render_old(
                old,
                old_options,
                "compare",
                compact=True,
                default_value=old_default,
            )
        with right:
            render_new(
                master,
                mapping,
                old,
                "compare",
                compact=True,
                default_query="ZYTIGA",
            )


if __name__ == "__main__":
    main()
