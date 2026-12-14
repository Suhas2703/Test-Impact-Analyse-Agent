from pathlib import Path

from app.agents.graph import ImportGraphBuilder


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_tsconfig_paths_with_comments_and_extends(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "tsconfig.base.json",
        '{\n  // shared options\n  "compilerOptions": {\n    "baseUrl": ".",\n'
        '    "paths": { "@shared/*": ["libs/shared/src/*"], },\n  },\n}\n',
    )
    # web/ inherits baseUrl + "@shared/*" from the base config (baseUrl is re-anchored).
    _write(tmp_path, "web/tsconfig.json", '{ "extends": "../tsconfig.base.json" }\n')
    # admin/ defines its own paths, which (as in TypeScript) replace the inherited ones.
    _write(
        tmp_path,
        "admin/tsconfig.json",
        '{ "extends": "../tsconfig.base.json",\n'
        "  /* app aliases */\n"
        '  "compilerOptions": { "baseUrl": "src", "paths": { "@/*": ["*"] } } }\n',
    )
    _write(tmp_path, "libs/shared/src/money.ts", "export const cents = 1;\n")
    _write(tmp_path, "web/src/total.ts", "import { cents } from '@shared/money';\n")
    _write(tmp_path, "admin/src/cart/total.ts", "export const total = 1;\n")
    _write(tmp_path, "admin/src/components/Cart.tsx", "import { total } from '@/cart/total';\n")
    _write(tmp_path, "admin/src/pages/Checkout.tsx", "import { Cart } from 'components/Cart';\n")
    _write(tmp_path, "admin/src/shared.ts", "import { cents } from '@shared/money';\n")
    _write(tmp_path, "admin/src/vendor.ts", "import React from 'react';\n")

    graph = ImportGraphBuilder().build(tmp_path)

    assert graph.imports["web/src/total.ts"] == {"libs/shared/src/money.ts"}
    assert graph.imports["admin/src/components/Cart.tsx"] == {"admin/src/cart/total.ts"}
    # Bare import resolved against admin's baseUrl "src".
    assert graph.imports["admin/src/pages/Checkout.tsx"] == {"admin/src/components/Cart.tsx"}
    assert "admin/src/shared.ts" not in graph.imports  # "@shared/*" was replaced in admin
    assert "admin/src/vendor.ts" not in graph.imports
    assert graph.dependents("admin/src/cart/total.ts")["admin/src/pages/Checkout.tsx"].depth == 2


def test_workspace_packages_resolve_to_source(tmp_path: Path) -> None:
    _write(tmp_path, "package.json", '{ "name": "root", "workspaces": ["packages/*"] }')
    _write(
        tmp_path,
        "packages/pricing/package.json",
        '{ "name": "@acme/pricing", "main": "dist/index.js" }',
    )
    _write(tmp_path, "packages/pricing/src/index.ts", "export * from './rules';\n")
    _write(tmp_path, "packages/pricing/src/rules.ts", "export const rule = 1;\n")
    _write(
        tmp_path,
        "packages/checkout/src/total.ts",
        "import { rule } from '@acme/pricing';\nimport { rule as r } from '@acme/pricing/rules';\n",
    )

    graph = ImportGraphBuilder().build(tmp_path)

    assert graph.imports["packages/checkout/src/total.ts"] == {
        "packages/pricing/src/index.ts",
        "packages/pricing/src/rules.ts",
    }
    assert "packages/pricing/package.json" not in graph.files
