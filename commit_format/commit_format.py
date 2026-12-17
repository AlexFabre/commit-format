# pylint: disable=C0114
# pylint: disable=C0115
# pylint: disable=C0116
# pylint: disable=C0302
# pylint: disable=R0902
# pylint: disable=R0904
# pylint: disable=R0912
# pylint: disable=R0914
# pylint: disable=R0915

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import asdict, dataclass
from enum import IntEnum, IntFlag
from importlib.metadata import PackageNotFoundError, version
from urllib.parse import urlparse

try:
    from commit_format import config as cfg
except ImportError:  # Run as a script: python commit_format/commit_format.py
    import config as cfg  # type: ignore[no-redef]


def get_version() -> str:
    try:
        return version("commit_format")
    except PackageNotFoundError:
        return "dev"


# ANSI escape codes for colors
RED = "\033[91m"
YELLOW = "\033[93m"
GREEN = "\033[92m"
BLUE = "\033[94m"
RESET = "\033[0m"

# Output settings, changed once by configure_colors().
_OUTPUT = {"color": True}


def configure_colors(mode: str):
    """
    Enable or disable colors.

    'always' and 'never' force the choice. 'auto' enables colors only when
    stdout is a terminal and NO_COLOR is not set (https://no-color.org).
    """
    if mode == "auto":
        enabled = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    else:
        enabled = mode == "always"
    _OUTPUT["color"] = enabled


def colors_enabled() -> bool:
    return _OUTPUT["color"]


def paint(color: str, text: str) -> str:
    """Wrap the text in the color, when colors are enabled."""
    return f"{color}{text}{RESET}" if colors_enabled() else text


class ExitCode(IntEnum):
    """Process exit codes."""

    OK = 0  # All checked commits pass, or there is nothing to check
    VIOLATIONS = 1  # At least one commit breaks a rule
    ERROR = 2  # Usage, config or git error: the check could not run


class Error(IntFlag):
    """Kinds of rule violations found in a commit (internal, not exit codes)."""

    HEADER_PATTERN_MISMATCH = 0x01
    BODY_MISSING = 0x02
    FOOTER_MISSING = 0x04
    FOOTER_PATTERN_MISMATCH = 0x08
    SPELLING_MISTAKES = 0x10
    LINE_LENGTH = 0x20
    URL_FORMAT = 0x40
    BLANK_LINE_MISSING = 0x80
    TRAILER_MISSING = 0x100
    TRAILER_FORBIDDEN = 0x200
    TRAILER_NOT_LAST = 0x400
    TRAILER_PATTERN_MISMATCH = 0x800
    SUBJECT_LENGTH = 0x1000


# The rule of the catalog (config.RULES) that each kind of violation belongs to.
ERROR_RULES = {
    Error.HEADER_PATTERN_MISMATCH: "subject-pattern",
    Error.BODY_MISSING: "body-required",
    Error.FOOTER_MISSING: "footer-pattern",
    Error.FOOTER_PATTERN_MISMATCH: "footer-pattern",
    Error.SPELLING_MISTAKES: "spelling",
    Error.LINE_LENGTH: "line-max-length",
    Error.URL_FORMAT: "url-format",
    Error.BLANK_LINE_MISSING: "blank-line-after-subject",
    Error.TRAILER_MISSING: "trailer-required",
    Error.TRAILER_FORBIDDEN: "trailer-forbidden",
    Error.TRAILER_NOT_LAST: "trailer-last",
    Error.TRAILER_PATTERN_MISMATCH: "trailer-pattern",
    Error.SUBJECT_LENGTH: "subject-max-length",
}


def rule_id(error: Error) -> str:
    """The rule of a kind of violation, e.g. 'line-max-length'."""
    return ERROR_RULES[error]


@dataclass
class Finding:
    """One rule violation found in a commit message."""

    commit: str
    rule: str
    message: str
    line: int | None = None
    severity: str = "error"


OUTPUT_FORMATS = ("text", "compact", "json", "github")


# Known template keys and their expected types, by section.
TEMPLATE_SCHEMA = {
    "header": {"pattern": str, "single_line": bool},
    "body": {"required": bool, "allow_empty": bool},
    "footer": {
        "pattern": str,
        "required": list,
        "forbidden": list,
        "last": str,
        "patterns": dict,
    },
    "spelling": {
        "config": str,
        "builtin": str,
        "dictionary": (str, list),
        "ignore_words": (str, list),
        "ignore_words_list": list,
    },
}

# Keys whose value is a path (or a list of paths), relative to the config file.
PATH_KEYS = {
    ("spelling", "config"),
    ("spelling", "dictionary"),
    ("spelling", "ignore_words"),
}

# The scissors line written by 'git commit -v', after a comment character.
SCISSORS = re.compile(r"^\S -{24} >8 -{24}$")

# A finding in codespell's report: "<path>:<line>: <word> ==> <fix>".
CODESPELL_LINE = re.compile(
    r"^(?P<path>.*):(?P<line>\d+): (?P<word>\S+) ==> (?P<fix>.+)$"
)

# A line that starts a trailer: "Token: value".
TRAILER_LINE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*\s*:")

# Keys whose value is a regular expression.
REGEX_KEYS = {("header", "pattern"), ("footer", "pattern")}

# Keys whose value is a table of regular expressions.
REGEX_TABLES = {("footer", "patterns")}


def is_url(url: str) -> bool:
    try:
        result = urlparse(url)
        return all([result.scheme, result.netloc])
    except ValueError:
        return False


def contains_url(string: str) -> bool:
    if "/" not in string:
        return False

    # Split on '(', ')', '[', ']', and space ' '
    word_list = re.split(r"[()\[\]\s]", string)

    for w in word_list:
        if is_url(w):
            return True

    return False


class CommitFormat:
    def __init__(
        self, verbosity=False, limit=None, spelling=True, output_format="text"
    ):
        self.verbosity = verbosity
        # Line limit from the command line; None uses the config's.
        self.limit = limit
        self.spelling = spelling
        self.output_format = output_format
        self.findings = []
        self.commit_template = None  # The config file, as read
        self.config = cfg.default_config()  # The config, normalized
        self.template_dir = "."

    def machine_output(self) -> bool:
        """True when stdout is reserved for findings (compact, json, github)."""
        return self.output_format != "text"

    def error(self, text: str):
        """Prints the given text in red (on stderr for machine output)."""
        if self.machine_output():
            print(text, file=sys.stderr)
        else:
            print(paint(RED, text))

    def warning(self, text: str):
        """Prints the given text in yellow (on stderr for machine output)."""
        if self.machine_output():
            print(text, file=sys.stderr)
        else:
            print(paint(YELLOW, text))

    def record(self, commit: str, error: Error, message: str, line=None, rule=None):
        """Record a finding without printing it. Return it, or None for a rule that is off."""
        rule = rule or rule_id(error)
        severity = self.config.severity(rule)
        if severity == "off":
            return None
        finding = Finding(commit, rule, message, line, severity)
        self.findings.append(finding)
        return finding

    def report(  # pylint: disable=too-many-arguments
        self,
        commit: str,
        error: Error,
        message: str,
        line=None,
        *,
        details=(),
        rule=None,
    ):
        """Record a finding. In text output, print it with its details."""
        finding = self.record(commit, error, message, line, rule)
        if finding is None:
            return
        suffix = " (warning)" if finding.severity == "warning" else ""
        self.info(paint(YELLOW, f"Commit {commit}: {message}{suffix}"))
        for detail in details:
            self.info(detail)

    def highlight_words_in_txt(self, text: str, words="", highlight_color=RED) -> str:
        """Prints the given text and highlights the words in the list."""
        for word in words:
            word = self.remove_ansi_color_codes(word)
            text = text[::-1].replace(
                f"{word}"[::-1], paint(highlight_color, word)[::-1], 1
            )[::-1]
        return text

    def remove_ansi_color_codes(self, text: str) -> str:
        ansi_escape_pattern = re.compile(r"\x1B[@-_][0-?]*[ -/]*[@-~]")
        return ansi_escape_pattern.sub("", text)

    def info(self, text: str):
        """Prints the given text, in text output only."""
        if not self.machine_output():
            print(text)

    def debug(self, text: str):
        """Prints the given text when verbose (on stderr for machine output)."""
        if self.verbosity:
            print(text, file=sys.stderr if self.machine_output() else sys.stdout)

    def git(self, *args: str, input_text: str | None = None) -> str:
        """Run a git command and return its output. Exit with ERROR if it fails."""
        self.debug(f"git {' '.join(args)}")
        try:
            result = subprocess.run(
                ["git", *args],
                input=input_text,
                capture_output=True,
                text=True,
                check=False,
            )
        except FileNotFoundError:
            self.error("git not found")
            sys.exit(ExitCode.ERROR)
        if result.returncode != 0:
            self.error(f"git {' '.join(args)} failed: {result.stderr.strip()}")
            sys.exit(ExitCode.ERROR)
        return result.stdout

    def ensure_repository(self):
        """Exit with ERROR when not inside a git work tree."""
        result = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            self.error("Not inside an active git repository")
            sys.exit(ExitCode.ERROR)

    def verify_ref(self, ref: str, kind: str):
        """Exit with ERROR when the ref does not resolve to a commit."""
        if not ref_exists(ref):
            self.error(f"{kind} '{ref}' not found.")
            sys.exit(ExitCode.ERROR)

    def verify_base(self, base_branch: str):
        """Exit with ERROR when the base branch does not resolve to a commit."""
        if ref_exists(base_branch):
            return
        message = f"Base branch '{base_branch}' not found."
        shallow = subprocess.run(
            ["git", "rev-parse", "--is-shallow-repository"],
            capture_output=True,
            text=True,
            check=False,
        )
        if shallow.stdout.strip() == "true":
            message += (
                " The repository is a shallow clone: fetch the base branch"
                " (for example 'git fetch origin main') or clone the full history"
                " ('fetch-depth: 0' with actions/checkout)."
            )
        else:
            message += " Check its name, fetch it, or set it with -b."
        self.error(message)
        sys.exit(ExitCode.ERROR)

    def get_current_branch(self) -> str:
        return self.git("rev-parse", "--abbrev-ref", "HEAD").strip()

    def list_unique_commits(self, current_branch, base_branch, no_merges=False) -> list:
        if current_branch != base_branch:
            self.verify_base(base_branch)
            return self.read_commits(f"{base_branch}..{current_branch}", no_merges)

        self.warning(
            f"Running on base branch {base_branch}. Use option -a to check base branch commits."
        )
        return None

    def list_all_commits(self, no_merges=False) -> list:
        return self.read_commits(None, no_merges)

    def read_commits(self, revision_range, no_merges=False) -> list:
        """
        Read the commits of a range with a single git call.

        Return (short hash, message, trailers) tuples, newest first. Trailers
        come from git's own parser, as (token, value) pairs.
        """
        output = self.git(
            "log",
            "-z",
            "--format=%h%x00%B%x00%(trailers:unfold,only,separator=%x1f)",
            *(["--no-merges"] if no_merges else []),
            *([revision_range] if revision_range else []),
        )
        fields = output.split("\0")
        commits = []
        for index in range(0, len(fields) - 2, 3):
            sha, message, trailers = fields[index : index + 3]
            commits.append(
                (sha.strip(), message.strip(), parse_trailer_lines(trailers, "\x1f"))
            )
        return commits

    def codespell_args(self) -> list:
        """Build codespell options from the [spelling] section of the template."""
        rules = self.config.rules["spelling"]
        args = []
        if "config" in rules:
            args += ["--config", self.template_path(rules["config"])]
        if "builtin" in rules:
            args += ["--builtin", rules["builtin"]]
        if "dictionary" in rules:
            # A custom dictionary replaces the default one, unless "-" is given.
            args += ["--dictionary", "-"]
            for path in as_list(rules["dictionary"]):
                args += ["--dictionary", self.template_path(path)]
        for path in as_list(rules.get("ignore_words", [])):
            args += ["--ignore-words", self.template_path(path)]
        if rules.get("ignore_words_list"):
            args += ["--ignore-words-list", ",".join(rules["ignore_words_list"])]
        return args

    def template_path(self, path: str) -> str:
        """Resolve a path of the config, relative to the config file."""
        return os.path.join(self.template_dir, path)

    def run_codespell(self, message: str) -> list:
        """Spell-check one message. Return (line number, word, fix) tuples."""
        return self.run_codespell_many([message])[0]

    def run_codespell_many(self, messages: list) -> list:
        """
        Spell-check several messages with a single codespell run.

        Each message is written to its own file in a temporary directory, and
        codespell checks the directory. Return one list of (line number, word,
        fix) tuples per message. Exit with ERROR when codespell itself fails.
        """
        findings = [[] for _ in messages]
        with tempfile.TemporaryDirectory() as directory:
            for index, message in enumerate(messages):
                path = os.path.join(directory, f"COMMIT_MSG_{index}")
                with open(path, "w", encoding="utf-8") as f:
                    f.write(message + "\n")
            result = subprocess.run(
                ["codespell", *self.codespell_args(), directory],
                capture_output=True,
                text=True,
                check=False,
            )
        # 0: no misspelling, 65: misspellings found. Anything else is an error.
        if result.returncode not in (0, 65):
            output = (result.stderr or result.stdout).strip()
            self.error(f"codespell failed (exit code {result.returncode}): {output}")
            sys.exit(ExitCode.ERROR)
        for path, line, word, fix in parse_codespell_output(result.stdout):
            index = int(os.path.basename(path).removeprefix("COMMIT_MSG_"))
            findings[index].append((line, word, fix))
        return findings

    def spell_check(self, commit: str, commit_message: str, findings=None) -> int:
        if findings is None:
            findings = self.run_codespell(commit_message)
        if not findings:
            return 0

        for line, word, fix in findings:
            self.record(commit, Error.SPELLING_MISTAKES, f"{word} ==> {fix}", line)
        self.info(paint(YELLOW, f"Commit {commit} has spelling mistakes"))
        self.info(f"---\n{highlight_findings(commit_message, findings)}")
        propositions = "\n".join(
            f"\tline {line}: {word} ==> {fix}" for line, word, fix in findings
        )
        self.info(f"---\nCodespell fix proposition:\n{propositions}\n---")
        return Error.SPELLING_MISTAKES

    def lines_length(self, commit: str, commit_message: str, length_limit) -> int:

        if length_limit == 0:
            return 0

        length_exceeded = 0
        line_number = 0
        url_format_error = False

        # This variable will handle the full commit message.
        # It's a line by line aggregation with the problematic words highlighted in RED.
        highlighted_commit_message = ""

        # Split the commit message into lines
        lines = commit_message.split("\n")

        # Check if any line exceeds the length limit
        for line in lines:
            line_number += 1
            removed_words = []

            if line_number > 1:
                # A line return must be manually added at the beginning of new lines
                # to rebuild the commit message.
                highlighted_commit_message += "\n"

            line_length = len(line)
            if line_length > length_limit:
                if contains_url(line):
                    # Check for lines containing URLs.
                    # Comply with expected format for URL: [index] url://...
                    # With the url-format rule off, such lines are not checked.
                    url_allowed = not self.config.enabled("url-format")
                    if url_allowed or (
                        is_url(line.split()[-1]) and len(line.split()) == 2
                    ):
                        highlighted_commit_message += line
                        continue
                    url_format_error = True
                    self.record(
                        commit,
                        Error.URL_FORMAT,
                        "bad URL format, expected: [index] url://...",
                        line_number,
                    )
                else:
                    self.record(
                        commit,
                        Error.LINE_LENGTH,
                        f"line exceeds {length_limit} chars limit ({line_length})",
                        line_number,
                    )

                length_exceeded += 1

                line_copy = line
                # Split the line into words
                while len(line_copy) > length_limit:
                    # Find the last space in the line
                    last_space_index = line_copy.rfind(" ")

                    removed_word = line_copy[(last_space_index + 1) :]
                    removed_words.append(removed_word)

                    # Remove the last word by slicing up to the last space (if there was any space)
                    if last_space_index == -1:
                        line_copy = ""
                    else:
                        line_copy = line_copy[:last_space_index]

            highlighted_commit_message += (
                f"{self.highlight_words_in_txt(line, removed_words)}"
            )

        err = 0
        if length_exceeded:
            if url_format_error is True:
                self.info(
                    paint(
                        YELLOW, f"Commit {commit}: bad URL format:\n[index] url://..."
                    )
                )
                err = Error.URL_FORMAT
            else:
                self.info(
                    paint(
                        YELLOW, f"Commit {commit}: exceeds {length_limit} chars limit"
                    )
                )
                err = Error.LINE_LENGTH
            self.info(f"---\n{highlighted_commit_message}\n---")

        return err

    def check_message(
        self, commit: str, message: str, trailers=None, spelling_findings=None
    ):
        """
        Run every enabled check on one message. Return the Error flags found.

        Trailers and spelling findings computed in advance for many commits can
        be passed in; otherwise they are computed for this message.
        """
        errors = 0
        if self.spelling_enabled():
            errors |= self.spell_check(commit, message, spelling_findings)
        if self.config.enabled("subject-max-length"):
            errors |= self.subject_length_check(commit, message)
        if self.config.enabled("line-max-length"):
            errors |= self.lines_length(commit, message, self.line_limit())
        if (
            self.config.enabled("blank-line-after-subject")
            and self.single_line_subject()
        ):
            errors |= self.blank_line_check(commit, message)
        errors |= self.template_check(commit, message, trailers)
        return errors

    def check_and_report(self, commit: str, message: str, strict: bool, **precomputed):
        """
        Check one message and print its result. Return True when it fails.

        A message fails on findings with the error severity, or on any finding
        when strict.
        """
        start = len(self.findings)
        self.check_message(commit, message, **precomputed)
        failing = [f for f in self.findings[start:] if strict or f.severity == "error"]
        if not failing:
            self.info(paint(GREEN, f"Commit {commit} OK"))
        return bool(failing)

    def spelling_enabled(self) -> bool:
        return self.spelling and self.config.enabled("spelling")

    def line_limit(self) -> int:
        """The line limit: from the command line if given, else from the config."""
        if self.limit is not None:
            return self.limit
        return self.config.option("line-max-length", "max")

    def read_message_file(self, path: str) -> str:
        """
        Read a commit message from a file, or from stdin when the path is '-'.

        The message is cleaned up the way git does before it records a commit:
        everything below the scissors line of 'git commit -v' is dropped, then
        comment lines (core.commentChar) and extra blank lines are removed.
        """
        try:
            if path == "-":
                text = sys.stdin.read()
            else:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
        except (OSError, UnicodeDecodeError) as exc:
            self.error(f"Cannot read commit message: {path}: {exc}")
            sys.exit(ExitCode.ERROR)

        lines = text.splitlines()
        for index, line in enumerate(lines):
            if SCISSORS.match(line):
                lines = lines[:index]
                break
        text = "\n".join(lines) + "\n"
        return self.git("stripspace", "--strip-comments", input_text=text).strip()

    def single_line_subject(self) -> bool:
        """The subject is the first line only, unless a legacy config opts out."""
        return not self.config.join_subject

    def subject_length_check(self, commit: str, commit_message: str) -> int:
        """The subject (first line) must not be longer than its own limit."""
        limit = self.config.option("subject-max-length", "max")
        subject = commit_message.split("\n", 1)[0]
        if len(subject) <= limit:
            return 0
        self.report(
            commit,
            Error.SUBJECT_LENGTH,
            f"subject exceeds {limit} chars limit ({len(subject)})",
            line=1,
            details=[f"---\n{subject[:limit]}{paint(RED, subject[limit:])}\n---"],
        )
        return Error.SUBJECT_LENGTH

    def blank_line_check(self, commit: str, commit_message: str) -> int:
        """The line after the subject must be empty."""
        lines = commit_message.splitlines()
        if len(lines) < 2 or lines[1].strip() == "":
            return 0
        self.report(
            commit,
            Error.BLANK_LINE_MISSING,
            "missing blank line after the subject",
            line=2,
            details=[f"---\n{lines[0]}\n{paint(RED, lines[1])}\n---"],
        )
        return Error.BLANK_LINE_MISSING

    def load_template(self, template_path: str):
        if not os.path.isfile(template_path):
            self.error(f"Config file not found or unreadable: {template_path}")
            sys.exit(ExitCode.ERROR)

        try:
            with open(template_path, encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError) as exc:
            self.error(f"Config file cannot be read: {template_path}: {exc}")
            sys.exit(ExitCode.ERROR)

        try:
            self.commit_template = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            # Legacy compatibility: older templates may leave regex patterns unquoted.
            # Normalizing keeps line numbers, so a second error points to the right line.
            try:
                self.commit_template = tomllib.loads(self._normalize_template(text))
            except tomllib.TOMLDecodeError as exc:
                message = f"Config file is not valid TOML: {template_path}: {exc}"
                if "\\" in str(exc):
                    message += (
                        ". Write regex patterns as TOML literal strings"
                        " ('...' or '''...''') to keep backslashes."
                    )
                self.error(message)
                sys.exit(ExitCode.ERROR)

        self._warn_control_characters(self.commit_template)
        self.template_dir = os.path.dirname(os.path.abspath(template_path))

        legacy = not {"version", "extends"} & self.commit_template.keys()
        if legacy:
            problems = validate_template(self.commit_template, self.template_dir)
        else:
            try:
                self.commit_template = cfg.resolve_extends(
                    self.commit_template,
                    self.template_dir,
                    (os.path.abspath(template_path),),
                )
            except cfg.ConfigError as exc:
                problems = exc.problems
            else:
                problems = cfg.validate(self.commit_template, self.template_dir)
        if problems:
            for problem in problems:
                self.error(f"Config {template_path}: {problem}")
            sys.exit(ExitCode.ERROR)

        if legacy:
            v1, join_subject = cfg.legacy_to_v1(self.commit_template)
            self.config = cfg.normalize(v1)
            self.config.join_subject = join_subject
            self.config.legacy = True
            self.warning(
                f"Config {template_path} uses the legacy format: add 'version = 1'"
                " and move its keys to [rules] (see the README)"
            )
        else:
            self.config = cfg.normalize(self.commit_template)

    def _warn_control_characters(self, table: dict, section: str = ""):
        """
        Warn about strings that contain control characters.

        In a TOML basic string ("..."), \\b is a backspace: a regex written there
        silently loses its word boundaries. Tabs and line breaks are ignored, since
        they match the same characters as their regex escapes.
        """
        for key, value in table.items():
            name = f"{section}.{key}" if section else key
            if isinstance(value, dict):
                self._warn_control_characters(value, name)
            elif isinstance(value, str):
                found = sorted(set(re.findall(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", value)))
                if found:
                    shown = ", ".join(repr(c) for c in found)
                    self.warning(
                        f"Config '{name}' contains control characters ({shown}):"
                        " a regex escape such as \\b was probably lost. Write it as"
                        " a TOML literal string: '...'"
                    )

    def _normalize_template(self, template_text: str) -> str:
        """
        Accept legacy bare regex values for `pattern` keys by quoting them.

        This keeps standard TOML parsing intact for valid templates while making
        older unquoted patterns usable as a compatibility fallback.
        """
        normalized_lines = []

        for line in template_text.splitlines():
            match = re.match(r"^(\s*pattern\s*=\s*)([^\"'\s].*?)\s*$", line)
            if match:
                prefix, value = match.groups()
                normalized_lines.append(f"{prefix}{json.dumps(value)}")
            else:
                normalized_lines.append(line)

        return "\n".join(normalized_lines)

    def parse_trailers(self, message: str) -> list:
        """
        Return the trailers of a message as (token, value) pairs, in order.

        Uses git's own rules (git interpret-trailers --parse): trailers are
        found in the last paragraph only, never in the subject.
        """
        output = self.git(
            "interpret-trailers", "--parse", "--no-divider", input_text=message + "\n"
        )
        return parse_trailer_lines(output, "\n")

    def split_message(self, message: str, single_line=True, trailers=None):
        """
        Splits a message into its header, body, and footer components.

        1. The header is the first line of the message. With `single_line` set
           to False (legacy behavior), it is every line up to the first blank
           line, joined with spaces.
        2. When the message has trailers, its last paragraph is the trailer
           block. The footer is the last line of that block.
        3. The body is everything between the header and the trailer block.
           Lines of the trailer block that are not trailers stay in the body.

        Args:
            message (str): The multi-line message to be split.
            single_line (bool): The header is the first line only.
            trailers (list): The message's trailers, from parse_trailers().
                Computed when not given.

        Returns:
            tuple: A tuple containing four elements:
                - header (str): The first line(s) of the commit message.
                - body (list of str): A list of lines representing the body of the message.
                - footer (str): The last trailer line, or "" without trailers.
                - lines (list of str): A list of all lines in the original message.

        """
        lines = message.splitlines()

        if not lines:
            return "", [], "", lines

        if trailers is None:
            trailers = self.parse_trailers(message)

        header = lines[0]
        body_start = 1
        if not single_line:
            while body_start < len(lines) and lines[body_start] != "":
                header += " " + lines[body_start]
                body_start += 1

        last = len(lines) - 1
        while last > 0 and not lines[last].strip():
            last -= 1

        body = lines[body_start : last + 1]
        footer = ""

        if trailers and last > 0:
            # The trailer block is the last paragraph.
            start = last
            while start > body_start and lines[start - 1].strip():
                start -= 1
            kept = []
            in_trailer = False
            for line in lines[start : last + 1]:
                if TRAILER_LINE.match(line):
                    in_trailer = True
                elif in_trailer and line[:1].isspace():
                    pass  # Continuation of a folded trailer
                else:
                    in_trailer = False
                    kept.append(line)
            body = lines[body_start:start] + kept
            footer = lines[last]

        self.debug(
            f"--HEADER--\n{header}\n---BODY---\n{body}\n--FOOTER--\n{footer}\n"
            f"--TRAILERS--\n{trailers}\n----------"
        )

        return header, body, footer, lines

    def template_check(self, commit: str, commit_message: str, trailers=None) -> int:
        """Check the subject, body, footer and trailer rules."""
        config = self.config
        if not any(config.enabled(rule) for rule in MESSAGE_MODEL_RULES):
            return 0

        errors = 0
        if trailers is None:
            trailers = self.parse_trailers(commit_message)
        # The footer check finds the footer line itself, from the message.
        header, body, *_ = self.split_message(
            commit_message, self.single_line_subject(), trailers
        )

        pattern = config.option("subject-pattern", "pattern")
        if config.enabled("subject-pattern") and not re.match(pattern, header):
            errors |= Error.HEADER_PATTERN_MISMATCH
            self.report(
                commit,
                Error.HEADER_PATTERN_MISMATCH,
                "header does not match required pattern",
                line=1,
                details=[f"Header: '{header}'", f"Expected pattern: {pattern}"],
            )

        if config.enabled("body-required") and not any(line.strip() for line in body):
            errors |= Error.BODY_MISSING
            self.report(commit, Error.BODY_MISSING, "commit body is empty")

        errors |= self.footer_check(commit, commit_message, trailers)
        return errors

    def footer_check(self, commit: str, message: str, trailers: list):
        """Check the footer line and the trailers against the trailer rules."""
        config = self.config
        errors = 0
        lines = message.splitlines()

        # The footer is the last line of the trailer block.
        last = len(lines) - 1
        while last > 0 and not lines[last].strip():
            last -= 1
        footer = lines[last] if trailers and last > 0 else ""

        # Footer line pattern, applied to the last line of the trailer block
        if config.enabled("footer-pattern"):
            footer_pattern = config.option("footer-pattern", "pattern")
            if footer == "":
                errors |= Error.FOOTER_MISSING
                self.report(
                    commit,
                    Error.FOOTER_MISSING,
                    "missing required footer section"
                    " (no trailer block such as 'Signed-off-by: ...')",
                )
            elif not re.match(footer_pattern, footer):
                errors |= Error.FOOTER_PATTERN_MISMATCH
                self.report(
                    commit,
                    Error.FOOTER_PATTERN_MISMATCH,
                    "footer line does not match pattern",
                    line=last + 1,
                    details=[
                        f"Footer: '{footer}'",
                        f"Expected pattern: {footer_pattern}",
                    ],
                )

        tokens = [token.lower() for token, _ in trailers]

        required = []
        if config.enabled("trailer-required"):
            required = [
                (t, "trailer-required")
                for t in config.option("trailer-required", "trailers")
            ]
        last_token = None
        if config.enabled("trailer-last"):
            last_token = config.option("trailer-last", "trailer")
            if last_token.lower() not in (t.lower() for t, _ in required):
                required.append((last_token, "trailer-last"))
        for token, rule in required:
            if token.lower() not in tokens:
                errors |= Error.TRAILER_MISSING
                self.report(
                    commit, Error.TRAILER_MISSING, f"missing trailer {token}", rule=rule
                )

        forbidden = []
        if config.enabled("trailer-forbidden"):
            forbidden = config.option("trailer-forbidden", "trailers")
        for token in forbidden:
            if token.lower() in tokens:
                errors |= Error.TRAILER_FORBIDDEN
                self.report(
                    commit,
                    Error.TRAILER_FORBIDDEN,
                    f"forbidden trailer {token}",
                    line=trailer_line(lines, token),
                )

        if (
            last_token
            and last_token.lower() in tokens
            and tokens[-1] != last_token.lower()
        ):
            errors |= Error.TRAILER_NOT_LAST
            self.report(
                commit,
                Error.TRAILER_NOT_LAST,
                f"last trailer must be {last_token}, found {trailers[-1][0]}",
                line=trailer_line(lines, trailers[-1][0]),
            )

        patterns = {}
        if config.enabled("trailer-pattern"):
            patterns = {
                k.lower(): v
                for k, v in config.option("trailer-pattern", "patterns").items()
            }
        for token, value in trailers:
            pattern = patterns.get(token.lower())
            if pattern is not None and not re.match(pattern, value):
                errors |= Error.TRAILER_PATTERN_MISMATCH
                self.report(
                    commit,
                    Error.TRAILER_PATTERN_MISMATCH,
                    f"trailer {token} does not match pattern",
                    line=trailer_line(lines, token),
                    details=[
                        f"Trailer: '{token}: {value}'",
                        f"Expected pattern: {pattern}",
                    ],
                )

        return errors


# Rules that need the message split into subject, body and trailers.
MESSAGE_MODEL_RULES = (
    "subject-pattern",
    "body-required",
    "footer-pattern",
    "trailer-required",
    "trailer-forbidden",
    "trailer-last",
    "trailer-pattern",
)


def trailer_line(lines: list, token: str) -> int | None:
    """The line number of the last trailer with this token, or None."""
    pattern = re.compile(rf"^{re.escape(token)}\s*:", re.IGNORECASE)
    for index in range(len(lines) - 1, -1, -1):
        if pattern.match(lines[index]):
            return index + 1
    return None


def format_findings(findings: list, output_format: str) -> str:
    """Format findings for machine-readable output."""
    if output_format == "json":
        return json.dumps([asdict(f) for f in findings], indent=2)
    if output_format == "github":
        return "\n".join(github_annotation(f) for f in findings)
    return "\n".join(compact_line(f) for f in findings)


def compact_line(finding: Finding) -> str:
    """One finding per line: '<commit>:<line>: <rule>: <message>'."""
    where = f"{finding.commit}:{finding.line}" if finding.line else finding.commit
    return f"{where}: {finding.rule}: {finding.message}"


def github_annotation(finding: Finding) -> str:
    """A GitHub Actions workflow command that creates an annotation."""

    def escape_data(text: str) -> str:
        return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")

    def escape_property(text: str) -> str:
        return escape_data(text).replace(":", "%3A").replace(",", "%2C")

    where = f"Commit {finding.commit}"
    if finding.line:
        where += f", line {finding.line}"
    title = escape_property(f"commit-format: {finding.rule}")
    return f"::{finding.severity} title={title}::{escape_data(f'{where}: {finding.message}')}"


def parse_trailer_lines(text: str, separator: str) -> list:
    """Split "Token: value" trailers separated by `separator` into pairs."""
    trailers = []
    for line in text.split(separator):
        if line.strip():
            token, _, value = line.partition(":")
            trailers.append((token.strip(), value.strip()))
    return trailers


def as_list(value) -> list:
    """Return the value as a list: a single string becomes a one-item list."""
    return [value] if isinstance(value, str) else list(value)


def validate_template(template: dict, base_dir: str = ".") -> list:
    """
    Return a list of problems in a loaded template: unknown keys, bad values.

    Paths are checked relative to base_dir, the directory of the config file.
    """
    problems = []

    unknown = cfg.unknown

    for section, table in template.items():
        if section not in TEMPLATE_SCHEMA:
            problems.append(
                unknown("section", f"[{section}]", section, TEMPLATE_SCHEMA)
            )
            continue
        if not isinstance(table, dict):
            problems.append(f"'{section}' must be a section: [{section}]")
            continue
        schema = TEMPLATE_SCHEMA[section]
        for key, value in table.items():
            name = f"{section}.{key}"
            if key not in schema:
                problems.append(unknown("key", f"'{name}'", key, schema))
                continue
            expected = schema[key]
            if not isinstance(value, expected):
                types = expected if isinstance(expected, tuple) else (expected,)
                type_names = " or ".join(t.__name__ for t in types)
                problems.append(f"'{name}' must be a {type_names}, got {value!r}")
                continue
            if isinstance(value, list) and not all(isinstance(i, str) for i in value):
                problems.append(f"'{name}' must be a list of strings, got {value!r}")
            if (section, key) in REGEX_KEYS:
                problems += check_regex(name, value)
            if (section, key) in REGEX_TABLES:
                for token, pattern in value.items():
                    problems += check_regex(f"{name}.{token}", pattern)
            if (section, key) in PATH_KEYS:
                for path in as_list(value):
                    if isinstance(path, str) and not os.path.isfile(
                        os.path.join(base_dir, path)
                    ):
                        problems.append(f"'{name}': file not found: {path}")
    return problems


check_regex = cfg.check_regex


def highlight_findings(message: str, findings: list) -> str:
    """
    Highlight the misspelled words of a message, on the lines they were found.

    Findings are (line number, word, fix) tuples. Every whole-word occurrence of
    a word on its line is highlighted, so a typo repeated on one line or on
    several lines is marked each time.
    """
    words_by_line = {}
    for line_number, word, _ in findings:
        words_by_line.setdefault(line_number, set()).add(word)

    lines = message.splitlines()
    for line_number, words in words_by_line.items():
        if not 1 <= line_number <= len(lines):
            continue
        # Longest first, so a word that contains another one is matched whole.
        alternatives = "|".join(
            re.escape(w) for w in sorted(words, key=len, reverse=True)
        )
        lines[line_number - 1] = re.sub(
            rf"(?<!\w)(?:{alternatives})(?!\w)",
            lambda m: paint(RED, m.group(0)),
            lines[line_number - 1],
        )
    return "\n".join(lines)


def parse_codespell_output(output: str) -> list:
    """
    Parse codespell's report, one finding per line: "<path>:<line>: <word> ==> <fix>".

    Return (path, line number, word, fix) tuples. Other lines are ignored.
    """
    findings = []
    for line in output.splitlines():
        match = CODESPELL_LINE.match(line)
        if match:
            findings.append(
                (
                    match["path"],
                    int(match["line"]),
                    match["word"],
                    match["fix"].strip(),
                )
            )
    return findings


def ref_exists(ref: str) -> bool:
    """Return True when the ref resolves to a commit."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return False
    return result.returncode == 0


def detect_base_branch() -> str:
    """
    Auto-detect the base branch.

    Use the remote's default branch, as 'origin/<name>', because CI checkouts
    often have no local copy of it. Otherwise use the first existing branch in
    a list of usual names, and fall back to 'main'.
    """
    try:
        result = subprocess.run(
            ["git", "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return "main"
    ref = result.stdout.strip()
    if result.returncode == 0 and ref.startswith("refs/remotes/"):
        # Output is like "refs/remotes/origin/main"
        return ref.removeprefix("refs/remotes/")
    for candidate in ("origin/main", "origin/master", "main", "master"):
        if ref_exists(candidate):
            return candidate
    return "main"


def find_config_file() -> str | None:
    """Auto-discover config file in current directory or git root."""
    candidates = [".commit-format.toml", ".commit-format"]

    # Check current directory first
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate

    # Check git root directory
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            git_root = result.stdout.strip()
            for candidate in candidates:
                path = os.path.join(git_root, candidate)
                if os.path.isfile(path):
                    return path
    except FileNotFoundError:
        pass

    return None


def main():
    parser = argparse.ArgumentParser(
        description="Perform various checks on commit messages.",
        epilog="exit codes: 0 all commits pass (or nothing to check), "
        "1 at least one commit has a violation, "
        "2 usage, config or git error",
    )
    parser.add_argument(
        "-V", "--version", action="version", version=f"%(prog)s {get_version()}"
    )
    parser.add_argument(
        "-ns",
        "--no-spelling",
        action="store_true",
        help="disable checking misspelled words",
    )
    parser.add_argument(
        "-l",
        "--limit",
        type=int,
        default=None,
        help="commit lines maximum length ('0' => no line limit). "
        "Default: rules.line-max-length in the config, or 72",
    )
    parser.add_argument(
        "-c",
        "--config",
        type=str,
        default=None,
        help="path to the config file. Default: .commit-format.toml or "
        ".commit-format, in the current directory or at the repository root",
    )
    parser.add_argument(
        "-t",
        "--template",
        type=str,
        default=None,
        help="deprecated, use -c/--config",
    )
    default_base = detect_base_branch()
    parser.add_argument(
        "-b",
        "--base",
        type=str,
        default=None,
        help="name of the base branch. Default: general.base in the config,"
        f" or '{default_base}'",
    )
    parser.add_argument(
        "--head",
        type=str,
        default=None,
        help="last commit to check, instead of the current branch. "
        "Checks the commits of BASE..HEAD",
    )
    parser.add_argument(
        "-a",
        "--all",
        action="store_true",
        help="check all commits (including base branch commits)",
    )
    parser.add_argument(
        "-f",
        "--file",
        type=str,
        default=None,
        help="check a single commit message read from FILE ('-' for stdin) "
        "instead of commits, for example in a commit-msg hook",
    )
    parser.add_argument(
        "--no-merges",
        action="store_true",
        help="skip merge commits",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="fail on warnings too, not only on errors",
    )
    parser.add_argument(
        "--format",
        choices=OUTPUT_FORMATS,
        default="text",
        help="output format. 'text' (default) for people, 'compact' for one "
        "finding per line, 'json' for scripts, 'github' for GitHub Actions "
        "annotations",
    )
    parser.add_argument(
        "--color",
        choices=["auto", "always", "never"],
        default="auto",
        help="colorize the output. Default 'auto': only on a terminal, "
        "and when NO_COLOR is not set",
    )
    parser.add_argument(
        "-v", "--verbosity", action="store_true", help="increase output verbosity"
    )
    args = parser.parse_args()
    configure_colors(args.color)

    commit_format = CommitFormat(
        verbosity=args.verbosity,
        limit=args.limit,
        spelling=not args.no_spelling,
        output_format=args.format,
    )

    template_path = args.config
    if args.template:
        commit_format.warning(
            "Option -t/--template is deprecated, use -c/--config instead"
        )
        template_path = template_path or args.template
    if not template_path:
        template_path = find_config_file()
        if template_path:
            commit_format.debug(f"Auto-discovered config: {template_path}")

    commit_format.info(f"Using config file: {template_path}")

    if template_path:
        commit_format.load_template(template_path)

    base = args.base or commit_format.config.base or default_base

    if commit_format.spelling_enabled() and not shutil.which("codespell"):
        commit_format.error(
            "codespell not found. Install it or use -ns to skip spelling checks"
        )
        sys.exit(ExitCode.ERROR)

    if args.file:
        label = "message" if args.file == "-" else os.path.basename(args.file)
        message = commit_format.read_message_file(args.file)
        failed = False
        if cfg.is_exempt(commit_format.config, message.split("\n", 1)[0]):
            commit_format.info(f"Commit {label} skipped (exempt)")
        else:
            failed = commit_format.check_and_report(label, message, args.strict)
        warn_deprecated(commit_format)
        finish(commit_format, ExitCode.VIOLATIONS if failed else ExitCode.OK)

    error_found = False
    commit_format.ensure_repository()
    current_branch = commit_format.get_current_branch()
    if args.head:
        commit_format.verify_ref(args.head, "Head")
        current_branch = args.head

    no_merges = args.no_merges or commit_format.config.exempt["merges"]
    if args.all is True:
        commit_list = commit_format.list_all_commits(no_merges)
    else:
        commit_list = commit_format.list_unique_commits(current_branch, base, no_merges)

    if commit_list is None:
        # Running on the base branch: nothing to check.
        finish(commit_format, ExitCode.OK)

    if not commit_list:
        commit_format.info(
            f"{paint(YELLOW, 'Warn:')} branch {paint(GREEN, current_branch)} "
            f"has no diff commit with base branch {paint(GREEN, base)}"
        )
        finish(commit_format, ExitCode.OK)

    commit_format.debug(
        f"Checking {paint(GREEN, str(len(commit_list)))} "
        f"commits on branch {paint(GREEN, current_branch)}"
    )

    pass_count = 0

    exempt = [c for c in commit_list if cfg.is_exempt(commit_format.config, c[1])]
    for commit, _, _ in exempt:
        commit_format.info(f"Commit {commit} skipped (exempt)")
    commit_list = [c for c in commit_list if c not in exempt]

    spelling_findings = [None] * len(commit_list)
    if commit_format.spelling_enabled():
        spelling_findings = commit_format.run_codespell_many(
            [message for _, message, _ in commit_list]
        )

    for (commit, commit_message, trailers), findings in zip(
        commit_list, spelling_findings, strict=True
    ):
        failed = commit_format.check_and_report(
            commit,
            commit_message,
            args.strict,
            trailers=trailers,
            spelling_findings=findings,
        )
        if failed:
            error_found = True
        else:
            pass_count += 1

    # Summary
    commit_format.info(
        f"{pass_count}/{len(commit_list)} commits passed, {len(commit_list) - pass_count} failed"
    )

    warn_deprecated(commit_format)

    finish(commit_format, ExitCode.VIOLATIONS if error_found else ExitCode.OK)


def finish(commit_format: CommitFormat, exit_code: ExitCode):
    """Print the findings for machine-readable output, then exit."""
    if commit_format.machine_output():
        output = format_findings(commit_format.findings, commit_format.output_format)
        if output:
            print(output)
    sys.exit(exit_code)


def warn_deprecated(commit_format: CommitFormat):
    """Warn about deprecated template options."""
    if (
        commit_format.commit_template
        and "allow_empty" in commit_format.commit_template.get("body", {})
    ):
        commit_format.warning(
            "Config option 'body.allow_empty' is deprecated. Use 'body.required' instead"
        )


if __name__ == "__main__":
    main()
