import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, make_pipeline
from sklearn.preprocessing import FunctionTransformer

from .policy import SEMANTIC
from .semantic import LocalModel, agent_text, cue_features, customer_text, model_profile, training_examples
from .semantic_inference import FEATURE_WEIGHTS, PARAMETER_VERSION


def fit(variant, training, predicates):
    features = FeatureUnion(
        [
            (
                "word",
                make_pipeline(
                    FunctionTransformer(agent_text), TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
                ),
            ),
            (
                "char",
                make_pipeline(
                    FunctionTransformer(agent_text),
                    TfidfVectorizer(analyzer="char", ngram_range=(3, 5), min_df=2, sublinear_tf=True),
                ),
            ),
            (
                "context",
                make_pipeline(
                    FunctionTransformer(customer_text),
                    TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True),
                ),
            ),
        ],
        transformer_weights={"context": FEATURE_WEIGHTS["context"]},
    )
    if variant == "contextual":
        features.transformer_list.append(
            ("cues", make_pipeline(FunctionTransformer(cue_features), TfidfVectorizer(sublinear_tf=True)))
        )
        features.transformer_weights["cues"] = FEATURE_WEIGHTS["cues"]
    matrix = features.fit_transform(
        [
            LocalModel._feature(item["agent"], item["previous"], item.get("following", ""))
            for item in training
        ]
    )
    labels = [item["category"] for item in training]
    models = tuple(
        LogisticRegression(C=7, class_weight="balanced", random_state=37, solver="liblinear").fit(
            matrix, np.asarray([label == predicate for label in labels], dtype=np.int8)
        )
        for predicate in predicates
    )
    return features, models


def export_parameters(directory: Path, variant: str):
    predicates = tuple(sorted(SEMANTIC))
    training = training_examples(variant)
    features, models = fit(variant, training, predicates)
    blocks = {}
    offset = 0
    for name, pipeline in features.transformer_list:
        vectorizer = pipeline[-1]
        rows = []
        for term, index in sorted(vectorizer.vocabulary_.items()):
            rows.append(
                [
                    term,
                    float(vectorizer.idf_[index]),
                    *[float(model.coef_[0, offset + index]) for model in models],
                ]
            )
        blocks[name] = rows
        offset += len(rows)
    metadata = {
        "version": PARAMETER_VERSION,
        "variant": variant,
        "profile": model_profile(variant, training, predicates),
        "predicates": predicates,
        "intercepts": [float(model.intercept_[0]) for model in models],
    }
    # One vocabulary entry per line keeps the exported parameters portable and diffable.
    with (directory / f"tfidf-{variant}.json").open("w", encoding="utf-8", newline="\n") as handle:
        encode = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode
        handle.write(encode(metadata)[:-1] + ',"blocks":{\n')
        for index, (name, rows) in enumerate(blocks.items()):
            if index:
                handle.write(",\n")
            handle.write(encode(name) + ":[\n" + ",\n".join(map(encode, rows)) + "\n]")
        handle.write("\n}}\n")


def main():
    parser = argparse.ArgumentParser(description="Export the established VoiceGuard classifier parameters.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for variant in ("baseline", "augmented", "contextual"):
        export_parameters(args.output, variant)


if __name__ == "__main__":
    main()
