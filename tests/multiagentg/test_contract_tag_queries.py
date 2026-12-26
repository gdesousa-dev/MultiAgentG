"""What the tag query of each language must yield, seen through `RepoMap.get_tags`.

One small source per language. The definitions are compared exactly: a missing one
hides a symbol from the map and an extra one ranks noise. The references listed are
the ones that must be there; a query may yield more. A reference on line -1 comes
from the lexer, which fills them in when a query yields definitions only.
"""

import re
from pathlib import Path
from typing import NamedTuple

import pytest

from multiagentg.application.repomap import RepoMap, get_scm_fname
from multiagentg.infrastructure.repomap import DiskRepoIO


class Case(NamedTuple):
    language: str
    filename: str
    source: str
    defs: set[tuple[int, str]]
    refs: set[tuple[int, str]]


class Tokens:
    def token_count(self, text: str) -> int:
        return len(text) // 4


CASES = [
    Case(
        "arduino",
        "blink.ino",
        (
            "void setup() {\n"
            "  prepare(13);\n"
            "}\n"
            "int twice(int value) {\n"
            "  return add(value, value);\n"
            "}\n"
        ),
        defs={(3, "twice"), (0, "setup")},
        refs={(4, "add"), (1, "prepare")},
    ),
    Case(
        "bash",
        "deploy.sh",
        (
            "#!/bin/bash\n"
            "TARGET=prod\n"
            "build_all() {\n"
            "  make release\n"
            "}\n"
            "function publish {\n"
            "  local stamp=now\n"
            "  build_all\n"
            "}\n"
            'publish "$TARGET"\n'
        ),
        defs={(2, "build_all"), (1, "TARGET"), (6, "stamp"), (5, "publish")},
        refs={(7, "build_all"), (9, "publish"), (3, "make")},
    ),
    Case(
        "c",
        "shapes.c",
        (
            "struct point { int x; int y; };\n"
            "struct opaque;\n"
            "union number { int i; float f; } shared;\n"
            "enum colour { RED, GREEN };\n"
            "typedef unsigned int count_t;\n"
            "int area(int w, int h) {\n"
            "  return multiply(w, h);\n"
            "}\n"
            "int declared(int w);\n"
        ),
        defs={
            (8, "declared"),
            (4, "count_t"),
            (5, "area"),
            (3, "colour"),
            (2, "number"),
            (0, "point"),
        },
        refs={(-1, "colour"), (-1, "multiply"), (-1, "count_t")},
    ),
    Case(
        "chatito",
        "order.chatito",
        (
            "%[order_food]('training': '10')\n"
            "    ~[please] bring me @[dish]\n"
            "\n"
            "~[please]\n"
            "    please\n"
            "    kindly\n"
            "\n"
            "@[dish]\n"
            "    soup\n"
            "    ~[please] bread\n"
        ),
        defs={(0, "order_food"), (3, "please"), (7, "dish")},
        refs={(1, "please"), (9, "please"), (1, "dish")},
    ),
    Case(
        "clojure",
        "core.clj",
        (
            "(ns shop.core)\n"
            "(defn total [items]\n"
            "  (reduce + items))\n"
            "(def tax-rate 21)\n"
            "(println (total [1 2]))\n"
        ),
        defs={(1, "total"), (3, "tax-rate")},
        refs={(4, "total"), (2, "reduce"), (4, "println")},
    ),
    Case(
        "commonlisp",
        "bank.lisp",
        (
            "(defun deposit (amount rest-args)\n"
            "  (credit amount))\n"
            "(defmacro with-ledger (name)\n"
            "  (open-ledger name))\n"
            "(defmethod describe-it ((item account))\n"
            "  (let ((balance (read-balance item)) (label (make-label)))\n"
            "    (show balance label)))\n"
            "(defclass account () ())\n"
            "(make-instance 'account)\n"
        ),
        defs={(2, "with-ledger"), (7, "account"), (4, "describe-it"), (0, "deposit")},
        refs={
            (8, "account"),
            (5, "read-balance"),
            (3, "open-ledger"),
            (6, "show"),
            (5, "make-label"),
            (1, "credit"),
        },
    ),
    Case(
        "cpp",
        "shapes.cpp",
        (
            "struct Point { int x; };\n"
            "class Shape {\n"
            " public:\n"
            "  int area() { return 1; }\n"
            "};\n"
            "enum Colour { RED };\n"
            "typedef int Count;\n"
            "union Number { int i; float f; } shared;\n"
            "int Shape::perimeter() { return compute(2); }\n"
            "int helper(int v) { return v; }\n"
        ),
        defs={
            (8, "perimeter"),
            (6, "Count"),
            (3, "area"),
            (0, "Point"),
            (5, "Colour"),
            (7, "Number"),
            (9, "helper"),
            (1, "Shape"),
        },
        refs={(-1, "compute"), (-1, "Shape")},
    ),
    Case(
        "csharp",
        "Store.cs",
        (
            "namespace Shop\n"
            "{\n"
            "    interface IStore : IBase { void Save(); }\n"
            "    class Store : StoreBase\n"
            "    {\n"
            "        Ledger ledger = null;\n"
            "        public void Save()\n"
            "        {\n"
            "            var made = new Invoice();\n"
            "            ledger.Write(made);\n"
            "        }\n"
            "    }\n"
            "    class Box<T> where T : Item { }\n"
            "}\n"
        ),
        defs={
            (12, "Box"),
            (6, "Save"),
            (0, "Shop"),
            (3, "Store"),
            (2, "IStore"),
            (2, "Save"),
        },
        refs={
            (5, "Ledger"),
            (2, "IBase"),
            (8, "Invoice"),
            (9, "Write"),
            (3, "StoreBase"),
        },
    ),
    Case(
        "d",
        "shapes.d",
        (
            "module geometry.shapes;\n"
            "struct Point { int x; }\n"
            "interface Drawable { void draw(); }\n"
            "class Shape {\n"
            "    this() { }\n"
            "    ~this() { }\n"
            "    void paint(Canvas canvas) { stroke(canvas); }\n"
            "}\n"
            "enum Colour { red, green }\n"
            "enum { alpha, beta }\n"
            "enum LIMIT = 10;\n"
            "union Number { int i; float f; }\n"
            "void run() {\n"
            "    Shape first;\n"
            "    launch(1);\n"
            "    convert!int(2);\n"
            "}\n"
        ),
        defs={
            (12, "run"),
            (5, "this"),
            (9, "alpha"),
            (2, "draw"),
            (8, "Colour"),
            (1, "Point"),
            (11, "Number"),
            (6, "paint"),
            (8, "green"),
            (0, "geometry.shapes"),
            (3, "Shape"),
            (4, "this"),
            (8, "red"),
            (10, "LIMIT"),
            (2, "Drawable"),
            (9, "beta"),
        },
        refs={
            (15, "convert"),
            (6, "stroke"),
            (6, "Canvas"),
            (13, "Shape"),
            (14, "launch"),
        },
    ),
    Case(
        "dart",
        "shop.dart",
        (
            "class Cart {\n"
            "  Cart(this.total);\n"
            "  factory Cart.empty() { return Cart(0); }\n"
            "  int get size => 1;\n"
            "  set limit(int v) {}\n"
            "  void addItem(String name) {\n"
            "    ledger.write(name);\n"
            "  }\n"
            "}\n"
            "mixin Priced {}\n"
            "extension Money on int {}\n"
            "enum Colour { red, green }\n"
            "typedef Callback = void Function();\n"
            "void main() {\n"
            "  var cart = Cart(3);\n"
            "  cart.total = 4;\n"
            "  launch(cart);\n"
            "}\n"
        ),
        defs={
            (10, "Money"),
            (11, "Colour"),
            (13, "main"),
            (9, "Priced"),
            (3, "size"),
            (12, "Callback"),
            (5, "addItem"),
            (0, "Cart"),
            (2, "empty"),
            (2, "Cart"),
            (4, "limit"),
        },
        refs={(16, "launch"), (14, "Cart"), (6, "write")},
    ),
    Case(
        "elisp",
        "tools.el",
        (
            "(defun greet (name)\n"
            "  (message name))\n"
            "(defsubst quick (x) x)\n"
            "(defmacro with-thing (body)\n"
            "  body)\n"
            "(defvar my-setting 1)\n"
        ),
        defs={(3, "with-thing"), (2, "quick"), (0, "greet")},
        refs={(-1, "message")},
    ),
    Case(
        "elixir",
        "shop.ex",
        (
            "defmodule Shop.Cart do\n"
            '  @doc "adds"\n'
            "  def add(cart, item) do\n"
            "    Enum.map(cart, item)\n"
            "    persist(cart)\n"
            "  end\n"
            "  def empty, do: build()\n"
            "  defp guarded(x) when x > 0 do\n"
            "    x |> finish\n"
            "  end\n"
            "  defmacro shout(x), do: x\n"
            "end\n"
            "defprotocol Sizeable do\n"
            "end\n"
        ),
        defs={
            (0, "Shop.Cart"),
            (6, "empty"),
            (7, "guarded"),
            (10, "shout"),
            (12, "Sizeable"),
            (2, "add"),
        },
        refs={(6, "build"), (4, "persist"), (3, "Enum"), (8, "finish"), (3, "map")},
    ),
    Case(
        "elm",
        "Main.elm",
        (
            "module Main exposing (view, Msg)\n"
            "\n"
            "import Html exposing (text)\n"
            "\n"
            "type Msg = Increment | Decrement\n"
            "\n"
            "update : Msg -> Int -> Int\n"
            "update msg model =\n"
            "    compute model\n"
            "\n"
            "start = Increment\n"
        ),
        defs={
            (10, "start"),
            (4, "Increment"),
            (4, "Decrement"),
            (4, "Msg"),
            (7, "update"),
            (0, "Main"),
        },
        refs={
            (10, "Increment"),
            (6, "Msg"),
            (8, "compute"),
            (0, "Msg"),
            (6, "Int"),
            (0, "view"),
            (2, "text"),
        },
    ),
    Case(
        "gleam",
        "shop.gleam",
        (
            "import gleam/io\n"
            "import gleam/list as lists\n"
            "\n"
            "pub type Colour {\n"
            "  Red\n"
            "  Green(Int)\n"
            "}\n"
            "\n"
            "pub external type Handle\n"
            "\n"
            "pub fn paint(colour: Colour) {\n"
            '  io.println("x")\n'
            "  helper(colour)\n"
            "  colour |> finish\n"
            "}\n"
        ),
        defs={(4, "Red"), (8, "Handle"), (3, "Colour"), (10, "paint"), (5, "Green")},
        refs={
            (11, "println"),
            (12, "helper"),
            (1, "gleam/list"),
            (13, "finish"),
            (10, "Colour"),
            (1, "lists"),
            (5, "Int"),
            (0, "gleam/io"),
        },
    ),
    Case(
        "go",
        "shop.go",
        (
            "package shop\n"
            "\n"
            'import "fmt"\n'
            "\n"
            "const Limit = 10\n"
            "\n"
            "var counter int\n"
            "\n"
            "type Store interface {\n"
            "\tSave()\n"
            "}\n"
            "\n"
            "type Cart struct {\n"
            "\ttotal int\n"
            "}\n"
            "\n"
            "type Alias int\n"
            "\n"
            "func NewCart() *Cart {\n"
            "\treturn build()\n"
            "}\n"
            "\n"
            "func (c *Cart) Add(item Item) {\n"
            "\tfmt.Println(item)\n"
            "\t(helper)(item)\n"
            "}\n"
        ),
        defs={
            (18, "NewCart"),
            (4, "Limit"),
            (6, "counter"),
            (12, "Cart"),
            (16, "Alias"),
            (22, "Add"),
            (8, "Store"),
            (0, "shop"),
        },
        refs={
            (22, "Cart"),
            (22, "Item"),
            (19, "build"),
            (18, "Cart"),
            (24, "helper"),
            (6, "int"),
            (23, "Println"),
        },
    ),
    Case(
        "java",
        "Store.java",
        (
            "class Store extends Base implements Saver {\n"
            "    void save() {\n"
            "        Invoice made = new Invoice();\n"
            "        made.write(1);\n"
            "        flush();\n"
            "    }\n"
            "}\n"
            "interface Saver {\n"
            "    void save();\n"
            "}\n"
        ),
        defs={(8, "save"), (7, "Saver"), (1, "save"), (0, "Store")},
        refs={(0, "Saver"), (2, "Invoice"), (3, "write"), (0, "Base"), (4, "flush")},
    ),
    Case(
        "javascript",
        "shop.js",
        (
            'const fs = require("fs");\n'
            "class Cart extends Base {\n"
            "  constructor() { this.total = 0; }\n"
            "  addItem(item) { store.write(item); }\n"
            "}\n"
            "function build() { return new Cart(); }\n"
            "function* walk() { yield 1; }\n"
            "const arrow = () => build();\n"
            "var legacy = function () {};\n"
            "exports.publish = () => 1;\n"
            "assigned = function () {};\n"
            "const handlers = { onClick: () => 2, size: 3 };\n"
            "let plain = 5;\n"
        ),
        defs={
            (11, "onClick"),
            (8, "legacy"),
            (1, "Cart"),
            (10, "assigned"),
            (3, "addItem"),
            (9, "publish"),
            (6, "walk"),
            (7, "arrow"),
            (5, "build"),
        },
        refs={(5, "Cart"), (7, "build"), (3, "write")},
    ),
    Case(
        "lua",
        "shop.lua",
        (
            "function build(a)\n"
            "  return make(a)\n"
            "end\n"
            "function Cart.create(a) end\n"
            "function Cart:add(item)\n"
            "  store.write(item)\n"
            "  self:notify(item)\n"
            "end\n"
            "local handler = function() end\n"
            "Cart.reset = function() end\n"
            "local t = { onClick = function() end, size = 3 }\n"
        ),
        defs={
            (8, "handler"),
            (9, "reset"),
            (10, "onClick"),
            (3, "create"),
            (0, "build"),
            (4, "add"),
        },
        refs={(5, "write"), (6, "notify"), (1, "make")},
    ),
    Case(
        "matlab",
        "shop.m",
        ("function out = total(items)\n  out = accumulate(items);\nend\n"),
        defs={(0, "total")},
        refs={(1, "accumulate")},
    ),
    Case(
        "matlab",
        "Cart.m",
        (
            "classdef Cart\n"
            "  methods\n"
            "    function add(obj, item)\n"
            "      store(item);\n"
            "      hold on\n"
            "    end\n"
            "  end\n"
            "end\n"
        ),
        defs={(2, "add"), (0, "Cart")},
        refs={(3, "store")},
    ),
    Case(
        "ocaml",
        "shop.ml",
        (
            "module Cart = struct\n"
            "  let empty = 0\n"
            "end\n"
            "module type STORE = sig end\n"
            "let add x y = combine x y\n"
            "let twice = fun x -> x\n"
            "let ( +++ ) a b = a\n"
            'external now : unit -> int = "caml_now"\n'
            "class account = object\n"
            "  method deposit = 1\n"
            "end\n"
            "let run o = o#deposit\n"
            "let piped = 3 |> render\n"
            "let applied = render @@ 3\n"
            "let q = Store.fetch 1\n"
        ),
        defs={
            (3, "STORE"),
            (7, "now"),
            (8, "account"),
            (9, "deposit"),
            (4, "add"),
            (0, "Cart"),
            (5, "twice"),
            (11, "run"),
            (6, "+++"),
        },
        refs={
            (12, "render"),
            (13, "@@"),
            (12, "|>"),
            (11, "deposit"),
            (4, "combine"),
            (14, "fetch"),
            (14, "Store"),
            (13, "render"),
        },
    ),
    Case(
        "ocaml_interface",
        "shop.mli",
        (
            "module Cart : sig end\n"
            "type colour = Red | Green\n"
            "val add : int -> int\n"
            'external now : unit -> int = "caml_now"\n'
        ),
        defs={(2, "add")},
        refs={(-1, "colour"), (-1, "now")},
    ),
    Case(
        "pony",
        "shop.pony",
        (
            "class Cart is Priced\n"
            "  new create() => None\n"
            "  fun add(item: String): U32 =>\n"
            "    compute(item)\n"
            "    env.log(item)\n"
            "actor Main\n"
            "  new create(env: Env) => None\n"
            "  be run() => None\n"
            "primitive Red\n"
            "struct Pair\n"
            "trait Priced\n"
            "interface Saver\n"
            "type Alias is Cart\n"
        ),
        defs={
            (11, "Saver"),
            (8, "Red"),
            (5, "Main"),
            (9, "Pair"),
            (0, "Cart"),
            (6, "create"),
            (1, "create"),
            (7, "run"),
            (2, "add"),
            (10, "Priced"),
            (12, "Alias"),
        },
        refs={(3, "compute"), (4, "log"), (12, "Cart"), (0, "Priced")},
    ),
    Case(
        "properties",
        "app.properties",
        ("server.host=localhost\nserver.url=http://${server.host}/\n"),
        defs={(0, "server.host"), (1, "server.url")},
        refs={(1, "server.host")},
    ),
    Case(
        "python",
        "shop.py",
        (
            "class Cart(Base):\n"
            "    size = 3\n"
            "    def add(self, item):\n"
            "        self.store.write(item)\n"
            "        local = 1\n"
            "        return build(item)\n"
            "def helper():\n"
            "    return Cart()\n"
        ),
        defs={(6, "helper"), (2, "add"), (0, "Cart")},
        refs={(5, "build"), (3, "write"), (7, "Cart")},
    ),
    Case(
        "r",
        "shop.R",
        (
            "total <- function(items) sum(items)\n"
            "other = function(x) stats::median(x)\n"
            "size <- 3\n"
        ),
        defs={(0, "total"), (1, "other")},
        refs={(0, "sum"), (1, "median")},
    ),
    Case(
        "racket",
        "shop.rkt",
        (
            "#lang racket\n"
            "(define (total items)\n"
            "  (apply-sum items))\n"
            "(define/contract (checked x) (-> any/c any/c) x)\n"
            "(define limit 10)\n"
        ),
        defs={(3, "checked"), (1, "total")},
        refs={(2, "apply-sum")},
    ),
    Case(
        "ruby",
        "shop.rb",
        (
            "module Shop\n"
            "  class Cart < Base\n"
            "    def add(item)\n"
            "      store.write(item)\n"
            "    end\n"
            "    def self.create\n"
            "      new\n"
            "    end\n"
            "    alias plus add\n"
            "  end\n"
            "  class Shop::Order\n"
            "  end\n"
            "  class << Registry\n"
            "  end\n"
            "end\n"
            'require "json"\n'
        ),
        defs={
            (1, "Cart"),
            (0, "Shop"),
            (10, "Order"),
            (8, "plus"),
            (5, "create"),
            (12, "Registry"),
            (2, "add"),
        },
        refs={(15, "require"), (3, "store"), (3, "write"), (6, "new"), (1, "Base")},
    ),
    Case(
        "rust",
        "shop.rs",
        (
            "mod store;\n"
            "struct Cart { total: u32 }\n"
            "enum Colour { Red }\n"
            "union Number { i: u32, f: f32 }\n"
            "type Alias = u32;\n"
            "trait Saver { fn save(&self); }\n"
            "impl Saver for Cart {\n"
            "    fn save(&self) { self.flush(); }\n"
            "}\n"
            'impl Colour { fn paint(&self) { draw(1); println!("x"); } }\n'
            "fn helper() {}\n"
            "macro_rules! shout { () => {} }\n"
        ),
        defs={
            (11, "shout"),
            (1, "Cart"),
            (2, "Colour"),
            (0, "store"),
            (10, "helper"),
            (5, "Saver"),
            (4, "Alias"),
            (7, "save"),
            (3, "Number"),
            (9, "paint"),
        },
        refs={(7, "flush"), (6, "Saver"), (9, "println"), (9, "Colour"), (9, "draw")},
    ),
    Case(
        "solidity",
        "Shop.sol",
        (
            'import "./Base.sol" as Lib;\n'
            'import {Token} from "./Token.sol";\n'
            "contract Shop is Ownable {\n"
            "    struct Item { uint price; }\n"
            "    enum State { Open, Closed }\n"
            "    event Sold(uint price);\n"
            "    function sell(uint price) public {\n"
            "        emit Sold(price);\n"
            "        check(price);\n"
            "        token.transfer(price);\n"
            "    }\n"
            "}\n"
            "interface IStore { }\n"
            "library MathLib { }\n"
            "function helper(uint x) pure returns (uint) { return x; }\n"
        ),
        defs={
            (13, "MathLib"),
            (4, "State"),
            (5, "Sold"),
            (14, "helper"),
            (2, "Shop"),
            (6, "sell"),
            (12, "IStore"),
            (3, "Item"),
        },
        refs={(7, "Sold"), (8, "check"), (1, "Token"), (2, "Ownable"), (9, "transfer")},
    ),
    Case(
        "swift",
        "Shop.swift",
        (
            "class Cart {\n"
            "    var total = 0\n"
            "    init(x: Int) { }\n"
            "    deinit { }\n"
            "    func add(item: String) { store(item) }\n"
            "    subscript(index: Int) -> Int { return 1 }\n"
            "}\n"
            "struct Point { let x = 1 }\n"
            "protocol Saver {\n"
            "    func save()\n"
            "}\n"
            "let limit = 10\n"
            "func helper() { }\n"
        ),
        defs={
            (7, "Point"),
            (12, "helper"),
            (1, "total"),
            (9, "save"),
            (8, "Saver"),
            (7, "x"),
            (4, "add"),
            (0, "Cart"),
            (2, "init"),
            (3, "deinit"),
            (5, "index"),
            (11, "limit"),
        },
        refs={(-1, "store")},
    ),
    Case(
        "udev",
        "99-usb.rules",
        (
            'ACTION!="add", GOTO="usb_end"\n'
            'ENV{ID_BUS}=="usb", ENV{MY_FLAG}="1"\n'
            'RUN+="/bin/tool $env{MY_NAME}"\n'
            'LABEL="usb_end"\n'
        ),
        defs={(3, "usb_end"), (1, "MY_FLAG")},
        refs={(2, "MY_NAME"), (1, "ID_BUS"), (0, "usb_end")},
    ),
]


def _tags(root: Path, filename: str, source: str):
    path = root / filename
    path.write_text(source, encoding="utf-8", newline="\n")
    repo_map = RepoMap(root=str(root), main_model=Tokens(), io=DiskRepoIO())
    return repo_map.get_tags(str(path), filename)


@pytest.mark.parametrize("case", CASES, ids=[case.filename for case in CASES])
def test_the_query_yields_the_symbols_of_the_language(case: Case, tmp_path: Path):
    tags = _tags(tmp_path, case.filename, case.source)
    assert {(t.line, t.name) for t in tags if t.kind == "def"} == case.defs
    assert case.refs <= {(t.line, t.name) for t in tags if t.kind == "ref"}
    assert {t.kind for t in tags} == {"def", "ref"}
    assert {(t.rel_fname, t.fname) for t in tags} == {
        (case.filename, str(tmp_path / case.filename))
    }


def test_every_supported_language_has_a_case():
    python = get_scm_fname("python")
    assert python is not None
    directory = python.parent
    shipped = {p.name.removesuffix("-tags.scm") for p in directory.glob("*-tags.scm")}
    assert shipped == {case.language for case in CASES}


def test_the_queries_use_only_the_captures_that_the_readme_explains():
    python = get_scm_fname("python")
    assert python is not None
    strange = {
        (query.name, capture)
        for query in python.parent.glob("*-tags.scm")
        for line in query.read_text("utf-8").splitlines()
        if not line.startswith(";")
        for capture in re.findall(r"@([\w.]+)", line)
        if not re.fullmatch(
            r"name\.(definition|reference)\.\w+|name\.unused|_\w+", capture
        )
    }
    assert strange == set()


def test_an_elixir_attribute_is_not_a_call(tmp_path: Path):
    source = (
        'defmodule A do\n  @moduledoc "x"\n  @limit compute(5)\n'
        "  @spec go(a) :: b\n  def go(a), do: limit(a)\nend\n"
    )
    tags = _tags(tmp_path, "a.ex", source)
    used = {t.name for t in tags if t.kind == "ref"}
    assert {"compute", "limit"} <= used
    assert not used & {"moduledoc", "spec"}
    assert (2, "limit") not in {(t.line, t.name) for t in tags}


def test_a_lua_function_is_known_by_its_last_part_in_every_form(tmp_path: Path):
    source = (
        "function a.b.one() end\nfunction a.b:two() end\n"
        "a.b.three = function() end\nfour = function() end\n"
        "local five <const> = function() end\nsix = { seven = function() end }\n"
        'a.b.eight("x") a.b:nine { 1 } ten "y"\n'
        "local other = 1\na.plain = other\n"
    )
    tags = _tags(tmp_path, "a.lua", source)
    defined = {t.name for t in tags if t.kind == "def"}
    assert defined == {"one", "two", "three", "four", "five", "seven"}
    assert {t.name for t in tags if t.kind == "ref"} == {"eight", "nine", "ten"}


def test_a_javascript_require_is_not_a_call(tmp_path: Path):
    tags = _tags(tmp_path, "a.js", 'const fs = require("fs");\nrun();\n')
    assert {(t.kind, t.name) for t in tags} == {("ref", "run")}


def test_a_javascript_constructor_is_not_a_definition(tmp_path: Path):
    tags = _tags(tmp_path, "a.js", "class A { constructor() {} go() {} }\n")
    assert {t.name for t in tags if t.kind == "def"} == {"A", "go"}


def test_a_c_struct_without_body_is_not_a_definition(tmp_path: Path):
    tags = _tags(tmp_path, "a.c", "struct opaque;\nint run(void) { return 1; }\n")
    assert {t.name for t in tags if t.kind == "def"} == {"run"}


def test_a_python_name_assigned_by_the_module_is_a_definition(tmp_path: Path):
    source = (
        "LIMIT = 10\nLOW, HIGH = 1, 2\nfirst = second = 0\n"
        "class A:\n    inside_class = 1\n"
        "def f():\n    inside_function = 2\n"
    )
    tags = _tags(tmp_path, "a.py", source)
    assert {t.name for t in tags if t.kind == "def"} == {
        "LIMIT",
        "LOW",
        "HIGH",
        "first",
        "second",
        "A",
        "f",
    }
