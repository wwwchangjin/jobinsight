"""Shared exact spelling aliases for search, learning and profile comparisons."""

import unicodedata

ALIASES = {
    "js": "javascript",
    "ts": "typescript",
    "node.js": "nodejs",
    "vue.js": "vuejs",
    "vue": "vuejs",
    "c语言": "c",
    "c 语言": "c",
    "vue3": "vuejs",
    "vue 3": "vuejs",
    "vue2": "vuejs",
    "react.js": "react",
    "k8s": "kubernetes",
    "golang": "go",
    "springboot": "spring boot",
    "springcloud": "spring cloud",
    "python3": "python",
    "powerbi": "power bi",
    "postgres": "postgresql",
    "ppt": "powerpoint",
    "团队合作": "团队协作",
    "ps": "photoshop",
    "ae": "after effects",
}


def folded(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def canonical(value):
    key = folded(value)
    return ALIASES.get(key, key)
