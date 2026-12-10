from app.services.import_resolver import ImportResolver

FLASK_LIKE = [
    "src/flask/__init__.py",
    "src/flask/app.py",
    "src/flask/cli.py",
    "src/flask/typing.py",
    "src/flask/json/__init__.py",
    "src/flask/globals.py",
    "src/flask/sansio/__init__.py",
    "src/flask/sansio/app.py",
    "examples/script_dir/main.py",
    "examples/script_dir/helpers.py",
]


def r():
    return ImportResolver(FLASK_LIKE)


def test_stdlib_import_inside_package_is_not_a_sibling_file():
    # `import typing as t` in a package is the standard library.
    assert r().resolve("src/flask/app.py", "typing", ["t"]) == []
    assert r().resolve("src/flask/app.py", "json", []) == []


def test_relative_submodule_import_with_alias():
    # from . import typing as ft  ->  flask/typing.py only
    assert r().resolve("src/flask/app.py", ".", ["ft"], aliases={"ft": "typing"}) == ["src/flask/typing.py"]
    # from .. import typing as ft (from a subpackage)
    assert r().resolve("src/flask/sansio/app.py", "..", ["ft"], aliases={"ft": "typing"}) == ["src/flask/typing.py"]


def test_from_package_import_submodule_does_not_depend_on_init():
    assert r().resolve("src/flask/app.py", ".", ["cli"]) == ["src/flask/cli.py"]


def test_from_package_import_attribute_depends_on_init():
    # `from . import Flask` takes a name defined in __init__.py
    assert r().resolve("src/flask/cli.py", ".", ["Flask"]) == ["src/flask/__init__.py"]
    # mixed: an attribute and a submodule
    assert r().resolve("src/flask/cli.py", ".", ["Flask", "globals"]) == [
        "src/flask/__init__.py", "src/flask/globals.py"]


def test_from_module_import_name():
    assert r().resolve("src/flask/app.py", ".globals", ["request"]) == ["src/flask/globals.py"]


def test_absolute_package_import():
    assert r().resolve("src/flask/app.py", "flask.globals", ["request"]) == ["src/flask/globals.py"]


def test_script_folder_still_resolves_sibling_modules():
    # A folder without __init__.py is a script directory on sys.path.
    assert r().resolve("examples/script_dir/main.py", "helpers", []) == ["examples/script_dir/helpers.py"]
