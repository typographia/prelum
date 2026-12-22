#!/usr/bin/env python3
"""Extract the pgf manual's `codeexample` blocks into stand-alone documents.

This is the T1a corpus of docs/02-acceptance.md: the examples in the
`tikz-*`, `base-*`, `tutorial*`, `pgfkeys` and `pgffor` chapters, 1,516 of
them.  Each block becomes one `.tex` file under the output directory, with
the chapter's accumulated preamble -- the `preamble=` and `setup code`
options that appear before it -- so a block that relies on a library or a
definition from an earlier example still builds.

The wrapper mirrors `extract-common.lua` in the manual: `article` with the
packages and colours its own test files load.  A `code only` block is
already a complete document and is written as it stands.

Not modelled: `remember picture` (skipped, as the manual's own extractor
does), the `width=`/`height=` layout options (they change the display box,
not the figure), and the LuaTeX-only chapters.
"""

import argparse
import hashlib
import pathlib
import re
import sys

BEGIN = "\\begin{codeexample}"
END = "\\end{codeexample}"

WRAP = r"""\documentclass{article}
\RequirePackage{amsmath,amssymb,calc,pifont}
\RequirePackage{fp,xcolor,pgf,tikz,xxcolor}
\colorlet{examplefill}{yellow!80!black}
\definecolor{graphicbackground}{rgb}{0.96,0.96,0.8}
\definecolor{codebackground}{rgb}{0.9,0.9,1}
\definecolor{animationgraphicbackground}{rgb}{0.96,0.96,0.8}
%% pgfmath seeds its generator from \time\times\year, which differs
%% between the two engines' runs (and between two runs of pdftex).  A fixed
%% seed makes the blocks that draw with `rnd` or `random steps` comparable.
\pgfmathsetseed{42}
%% The engine keeps a fixed clock -- it must not read the host's -- so a
%% block that prints \the\year or draws a calendar of it can never agree
%% with a reference that reads the real one.  Both sides get the date the
%% engine uses: noon, 4 July 1776.
\year=1776 \month=7 \day=4 \time=720
%% The manual's own preamble, which its blocks assume: an image is named
%% `brave-gnu-world-logo.25` and lives in `images/`.
\graphicspath{{images/}}
%(libraries)s
%(preamble)s
\begin{document}
%(body)s
\end{document}
"""


def option(opts: str, name: str) -> str | None:
    """The value of `name` in an option list, or "" when it is a flag.

    The manual writes an option list over several lines, so a key does not
    start at the beginning of the string nor right after a comma: the
    whitespace before it belongs to the list, not to the previous value.
    That one detail decides whether `preamble=` and `setup code` are seen at
    all, and a block whose preamble is dropped fails on a control sequence
    the preamble defines.
    """
    i = 0
    while i < len(opts):
        # A key starts after any run of separators.
        while i < len(opts) and opts[i] in " \t\r\n,":
            i += 1
        if i >= len(opts):
            return None
        end = i + len(name)
        # The character after the name is what separates it from a longer
        # key: `preamble` is not `preambles`.
        if opts.startswith(name, i) and (end == len(opts) or opts[end] in " \t\r\n=,"):
            j = end
            while j < len(opts) and opts[j] in " \t\r\n":
                j += 1
            if j < len(opts) and opts[j] == "=":
                j += 1
                while j < len(opts) and opts[j] in " \t\r\n":
                    j += 1
                if j < len(opts) and opts[j] == "{":
                    depth, k = 0, j
                    while k < len(opts):
                        if opts[k] == "{":
                            depth += 1
                        elif opts[k] == "}":
                            depth -= 1
                            if depth == 0:
                                return opts[j + 1 : k]
                        k += 1
                    return opts[j + 1 :]
                k = opts.find(",", j)
                return opts[j:] if k < 0 else opts[j:k]
            return ""
        # Another key: skip to the next separator that is not inside a
        # value.  The manual separates keys with commas *or* with nothing
        # but a line break, and the two spellings occur in the same option
        # list:
        #
        #     \begin{codeexample}[
        #         preamble={\usetikzlibrary{circuits.ee.IEC}}
        #         pre={\tikzset{circuit declare annotation=...}}]
        #
        # A scan that only stops at a comma walks over that `pre=` and
        # returns nothing for it, so the block loses the definition it says
        # it assumes -- and then no engine can set it.
        depth = 0
        while i < len(opts):
            if opts[i] == "{":
                depth += 1
            elif opts[i] == "}":
                depth -= 1
            elif opts[i] in ",\n" and depth == 0:
                break
            i += 1
        i += 1
    return None


def display_only(opts: str) -> bool:
    """Whether a `codeexample` option shows code without executing it.

    pgf's `code only` and `multipage` options both set `\\code@executefalse`
    (`pgfmanual-en-macros.tex:1619,1621`): the block is a listing, not a
    document to run.  `multipage` is used for raw SVG listings such as
    `library-rdf/026`, whose `#` characters would otherwise be set in
    horizontal mode and fail in every engine.  `setup code` is handled
    before this check, because a `setup code, multipage` block still
    contributes the definitions later examples rely on.
    """
    if option(opts, "code only") is not None:
        return True
    if option(opts, "multipage") is not None:
        return True
    execute = option(opts, "execute code")
    return execute is not None and execute.strip().lower() in {
        "false",
        "0",
        "no",
        "off",
    }


def stamp() -> str:
    """A short digest of this extractor.

    A corpus outlives the tool that wrote it, and a block extracted by an
    older version of this script reads exactly like a block the engine
    cannot set.  Writing the digest beside the documents lets a gate say
    which of the two it is looking at.
    """
    return hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest()[:16]


def blocks(text: str):
    """Every codeexample in `text`, as (start, options, body).

    The option list is scanned, not matched: an option value may hold a
    `]` of its own -- `preamble={\\tikz \\shade[...] ...}` does -- and a
    regex that stops at the first `]` cuts the value in half and puts the
    rest in the body, where it no longer balances.
    """
    pos = 0
    while True:
        at = text.find(BEGIN, pos)
        if at < 0:
            return
        i = at + len(BEGIN)
        opts = ""
        if i < len(text) and text[i] == "[":
            depth = 0
            j = i + 1
            while j < len(text):
                ch = text[j]
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                elif ch == "]" and depth == 0:
                    break
                j += 1
            opts = text[i + 1 : j]
            i = j + 1
        end = text.find(END, i)
        if end < 0:
            return
        yield at, opts, text[i:end]
        pos = end + len(END)


def lua_declarations(text: str, spans: list[tuple[int, int]]) -> list[tuple[int, str]]:
    r"""The chapter's own `\directlua{...}` declarations, and where each ends.

    A graph-drawing chapter declares its algorithm with `\directlua` in the
    prose, right after the `codeexample` that shows the same code, and the
    examples after it use the key it declares.  The block alone therefore
    names a key nothing has defined -- neither engine can set it, because
    the definition is not in the document.  Carrying the declarations into
    every later block is what the manual's own run does; they are guarded by
    `\ifdefined\directlua` so a pdfTeX pass, which has no such primitive,
    still sees the document it saw before.
    """
    found: list[tuple[int, str]] = []
    at = 0
    while True:
        at = text.find("\\directlua", at)
        if at < 0:
            return found
        inside = any(start <= at < end for start, end in spans)
        j = at + len("\\directlua")
        while j < len(text) and text[j] in " \t\r\n":
            j += 1
        if inside or j >= len(text) or text[j] != "{":
            at = j
            continue
        depth, k = 0, j
        while k < len(text):
            if text[k] == "{":
                depth += 1
            elif text[k] == "}":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        found.append((k + 1, text[at : k + 1]))
        at = k + 1


IMAGE_DECL = re.compile(r"\\pgfdeclareimage(\s*\[[^\]]*\])?\s*\{([^}]*)\}")
MIXIN = re.compile(r"\\begin\{colormixin\}\{([^}]*)\}")


def alternate_image_names(body: str) -> str:
    """Give the manual's alternate image names the spelling pgf looks up.

    The chapter explains that under a colormixin an image is looked up as
    its name with the mixin appended, and then declares the three images a
    block uses in three different spellings: `{image1.!25!white}`,
    `{image2.25!white}` and `{image3.white}`.  pgf appends the mixin
    without a dot, so only a name of the form `base!25!white` is found, and
    the block as printed cannot be set by any engine.  The block itself is
    consistent -- one mixin, three sizes of one image -- so the names are
    brought to the one spelling that means what the chapter says.
    """
    mix = MIXIN.search(body)
    if mix is None:
        return body
    suffix = "!" + mix.group(1).strip().lstrip("!")

    def fix(m: re.Match) -> str:
        name = m.group(2)
        if "." not in name:
            return m.group(0)
        base = re.split(r"[.!]", name, 1)[0].strip()
        return f"\\pgfdeclareimage{m.group(1) or ''}{{{base}{suffix}}}"

    return IMAGE_DECL.sub(fix, body)


# `plot [...] function{...}` runs gnuplot through \write18 and writes a
# table named after the job; without gnuplot the reference cannot build the
# block either, so it is not part of the corpus.
GNUPLOT = re.compile(r"plot\s*\[[^\]]*\]\s*function", re.S)


def is_load_line(line: str) -> bool:
    return line.startswith("\\usetikzlibrary") or line.startswith("\\usepgflibrary")


def strip_comments(text: str) -> str:
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("%"))


LIBRARIES = re.compile(r"\\usetikzlibrary\s*\{([^}]*)\}", re.S)


def manual_libraries(path: pathlib.Path) -> str:
    """The manual's own `\\usetikzlibrary` list, as one line.

    A codeexample's `preamble=` is the manual's claim about what a reader
    needs, and for some blocks the claim is short -- `datavisualization`'s
    `data group` needs the library the block does not name.  The manual
    itself never notices, because its preamble loads every library it
    documents (`pgfmanual-en-main-preamble.tex`); taking the same list is
    what makes a block a document both engines can set, which is what the
    gate can compare.  Only the first list is taken: the ones further down
    sit inside `\\ifluatex` and are not pdfTeX's.
    """
    if not path.exists():
        return ""
    text = strip_comments(path.read_text(encoding="utf-8", errors="replace"))
    found = LIBRARIES.findall(text)
    names = [n.strip() for n in re.split(r"[,\s]+", found[0]) if n.strip()] if found else []
    # `external` is the manual's own figure cache: it makes a Makefile and
    # shells out to `pdflatex`, and no block's drawing depends on it.  Its
    # LuaTeX branch also needs character codes above 255 (it builds the
    # escape characters of a file name with `\char`), which this engine's
    # eight-bit tokens cannot express -- so loading it in every block would
    # turn a build tool into a failure no document asked for.  A block that
    # documents `external` still loads it from its own preamble.
    names = [n for n in names if n != "external"]
    out = "\\usetikzlibrary{" + ",".join(names) + "}" if names else ""
    # The graph-drawing libraries are Lua, and the manual loads them next to
    # the TikZ ones.  Without them `pgf.gd` is nil and a chapter's
    # `\directlua` declaration cannot run, so a block that uses an algorithm
    # the chapter declared has nothing to draw with.  Guarded, because
    # pdfTeX has no `\directlua` and `\usegdlibrary` is Lua-only.
    gd = re.findall(r"\\usegdlibrary\s*\{([^}]*)\}", text)
    if gd:
        # Only the first list, like the TikZ one: the later calls load the
        # C and C++ example algorithms, which are not installed and are
        # behind `\ifluatex` in the manual for that reason.
        names = [n.strip() for n in re.split(r"[,\s]+", gd[0]) if n.strip()]
        # `\usegdlibrary` is defined by the `graphdrawing` TikZ library,
        # which the manual loads on the line before it.
        out += (
            "\n\\ifdefined\\directlua\\usetikzlibrary{graphdrawing}"
            "\\usegdlibrary{" + ",".join(names) + "}\\fi"
        )
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    root = pathlib.Path(__file__).resolve().parent.parent
    ap.add_argument(
        "--refs", default=str(root.parent / "refs/macros/pgf/doc/generic/pgf")
    )
    ap.add_argument("--out", required=True)
    ap.add_argument("--chapter", default="*")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument(
        "--manual-prelude",
        action="store_true",
        help="load the manual's own library list in every block",
    )
    args = ap.parse_args()

    refs = pathlib.Path(args.refs)
    out = pathlib.Path(args.out)
    # The stamp goes down before the first document: it says who wrote the
    # directory, which is true even if this run stops half way.
    out.mkdir(parents=True, exist_ok=True)
    (out / ".extracted-by").write_text(stamp() + "\n", encoding="utf-8")
    libraries = (
        manual_libraries(refs / "pgfmanual-en-main-preamble.tex")
        if args.manual_prelude
        else ""
    )
    written = skipped = 0
    for chapter in sorted(refs.glob(f"pgfmanual-en-{args.chapter}.tex")):
        text = strip_comments(chapter.read_text(encoding="utf-8", errors="replace"))
        preamble: list[str] = []
        setup: list[str] = []
        seen: set[str] = set()
        extracted = list(blocks(text))
        # A `\directlua` sitting between two examples is part of the state
        # the later examples run in, exactly like a `pre=` option.
        spans = [(start, text.find(END, start)) for start, _, _ in extracted]
        declarations = lua_declarations(text, spans)
        for n, (at, opts, body) in enumerate(extracted, 1):
            if "remember picture" in body:
                skipped += 1
                continue
            if GNUPLOT.search(body):
                skipped += 1
                continue
            # `setup code` marks the block itself as setup: its body is the
            # definitions the examples after it rely on, not an example.
            if option(opts, "setup code") is not None:
                for line in body.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    if is_load_line(line):
                        if line not in seen:
                            seen.add(line)
                            preamble.append(line)
                    else:
                        setup.append(line)
                continue
            pre = option(opts, "preamble")
            if pre:
                # The option means what it says: the snippet belongs in the
                # preamble.  Splitting it line by line loses whatever a
                # `\def` or `\usepgfmodule` in it sets up.
                snippet = pre.strip()
                if snippet and snippet not in seen:
                    seen.add(snippet)
                    preamble.append(snippet)

            body = body.strip("\n")
            # `render instead=` is the manual's way of showing an abbreviated
            # example and rendering the whole one: the shown code is elided
            # with `...` and does not compile, the given code does.  It is
            # the body that gets set.
            shown = option(opts, "render instead")
            if shown and shown.strip():
                body = shown.strip()
            # `pre=` is code the example assumes has already run: a data
            # group another block defined, a style another key set.  It
            # draws nothing itself, so it goes first in the body.
            early = option(opts, "pre")
            if early and early.strip():
                # The value passes through pgfkeys, which collapses a
                # doubled `#` to one; the manual's source doubles them for
                # that reason and says so in a comment.
                body = early.strip().replace("##", "#") + "\n" + body
            # `post=` is the other half: a `pre` that opens a group or a box
            # is closed by a `post`, and without it the block ends inside
            # the box and draws nothing.
            late = option(opts, "post")
            if late and late.strip():
                body = body + "\n" + late.strip().replace("##", "#")
            # The declarations the chapter made before this block.  Guarded,
            # so a pass without `\directlua` (pdfTeX's) is unaffected.
            early_lua = [src for end, src in declarations if end <= at]
            if early_lua:
                body = (
                    "\\ifdefined\\directlua\n"
                    + "\n".join(early_lua)
                    + "\n\\fi\n"
                    + body
                )
            body = alternate_image_names(body)
            if display_only(opts):
                # A `code only`/`multipage` block is shown but not run: it
                # may be plain TeX, a raw SVG listing, or a fragment with its
                # own \documentclass, and the manual's own extractor skips
                # these too (extract-common.lua).
                skipped += 1
                continue
            else:
                doc = WRAP % {
                    "libraries": libraries,
                    "preamble": "\n".join(preamble),
                    "body": "\n".join(setup) + "\n" + body if setup else body,
                }
            target = out / chapter.stem.replace("pgfmanual-en-", "")
            target.mkdir(parents=True, exist_ok=True)
            (target / f"{n:03}.tex").write_text(doc, encoding="utf-8")
            written += 1
            if args.limit and written >= args.limit:
                print(f"{written} documents, {skipped} skipped ({args.out})")
                return 0
    print(f"{written} documents, {skipped} skipped ({args.out})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
