# pylint: disable=C0114
# pylint: disable=C0115
# pylint: disable=C0116
# pylint: disable=R0903

import subprocess

import pytest

from commit_format.commit_format import (
    RED,
    RESET,
    CommitFormat,
    Error,
    Finding,
    colors_enabled,
    compact_line,
    configure_colors,
    contains_url,
    find_config_file,
    get_version,
    github_annotation,
    highlight_findings,
    is_url,
    paint,
    parse_codespell_output,
    validate_template,
)


class TestIsUrl:
    def test_valid_https_url(self):
        assert is_url("https://github.com/user/repo") is True

    def test_valid_http_url(self):
        assert is_url("http://example.com") is True

    def test_valid_url_with_path(self):
        assert is_url("https://example.com/path/to/resource") is True

    def test_invalid_url_no_scheme(self):
        assert is_url("example.com") is False

    def test_invalid_url_no_netloc(self):
        assert is_url("https://") is False

    def test_plain_text(self):
        assert is_url("just some text") is False

    def test_empty_string(self):
        assert is_url("") is False

    def test_file_path(self):
        assert is_url("/path/to/file") is False


class TestContainsUrl:
    def test_line_with_url(self):
        assert contains_url("Check this https://example.com for details") is True

    def test_line_without_url(self):
        assert contains_url("This is just plain text") is False

    def test_url_in_parentheses(self):
        assert contains_url("See (https://example.com) for more") is True

    def test_url_in_brackets(self):
        assert contains_url("[1] https://example.com") is True

    def test_no_slash_quick_exit(self):
        assert contains_url("no slashes here") is False

    def test_path_not_url(self):
        assert contains_url("see src/main.py for details") is False


class TestCommitFormatInit:
    def test_default_verbosity(self):
        cf = CommitFormat()
        assert cf.verbosity is False
        assert cf.commit_template is None

    def test_verbosity_enabled(self):
        cf = CommitFormat(verbosity=True)
        assert cf.verbosity is True


class TestSplitMessage:
    def test_header_only(self):
        cf = CommitFormat()
        header, body, footer, lines = cf.split_message("fix: simple fix")
        assert header == "fix: simple fix"
        assert body == []
        assert footer == ""
        assert lines == ["fix: simple fix"]

    def test_header_and_body(self):
        cf = CommitFormat()
        message = "fix: bug fix\n\nThis fixes the bug in the parser."
        header, body, footer, lines = cf.split_message(message)
        assert header == "fix: bug fix"
        assert body == ["", "This fixes the bug in the parser."]
        assert footer == ""
        assert len(lines) == 3

    def test_header_body_and_footer(self):
        cf = CommitFormat()
        message = (
            "feat: new feature\n\nAdded new functionality.\n\nSigned-off-by: Author"
        )
        header, body, footer, lines = cf.split_message(message)
        assert header == "feat: new feature"
        assert body == ["", "Added new functionality.", ""]
        assert footer == "Signed-off-by: Author"
        assert len(lines) == 5

    def test_footer_with_trailing_empty_lines(self):
        cf = CommitFormat()
        message = "fix: bug\n\nBody text.\n\nSigned-off-by: Author\n\n"
        header, body, footer, lines = cf.split_message(message)
        assert header == "fix: bug"
        assert body == ["", "Body text.", ""]
        assert footer == "Signed-off-by: Author"
        assert len(lines) == 6

    def test_second_line_is_body(self):
        cf = CommitFormat()
        message = "fix: bug\nline 2\n\nBody text.\nSigned-off-by: Author\n\n"
        header, body, footer, lines = cf.split_message(message)
        assert header == "fix: bug"
        assert body == ["line 2", "", "Body text."]
        assert footer == "Signed-off-by: Author"
        assert len(lines) == 6

    def test_multi_line_header_legacy(self):
        cf = CommitFormat()
        message = "fix: bug\nheader line 2\n\nBody text.\nSigned-off-by: Author\n\n"
        header, body, footer, lines = cf.split_message(message, single_line=False)
        assert header == "fix: bug header line 2"
        assert body == ["", "Body text."]
        assert footer == "Signed-off-by: Author"
        assert len(lines) == 6

    def test_empty_message(self):
        cf = CommitFormat()
        header, body, footer, lines = cf.split_message("")
        assert header == ""
        assert body == []
        assert footer == ""
        assert len(lines) == 0


class TestLinesLength:
    def test_all_lines_within_limit(self):
        cf = CommitFormat()
        message = "Short header\n\nShort body line."
        errors = cf.lines_length("abc123", message, 72)
        assert errors == 0

    def test_line_exceeds_limit(self):
        cf = CommitFormat()
        message = "fix: bug\n\n" + "a" * 80
        errors = cf.lines_length("abc123", message, 72)
        assert errors == Error.LINE_LENGTH

    def test_limit_disabled(self):
        cf = CommitFormat()
        message = "a" * 200
        errors = cf.lines_length("abc123", message, 0)
        assert errors == 0

    def test_url_line_allowed(self):
        cf = CommitFormat()
        message = "fix: add reference\n\n[1] \
            https://example.com/very/long/path/to/resource/with/very/long/url"
        errors = cf.lines_length("abc123", message, 50)
        assert errors == 0

    def test_url_wrong_format(self):
        cf = CommitFormat()
        # URL line without proper [index] format
        message = (
            "fix: refs\n\nSee this very long line with url https://example.com/path"
        )
        errors = cf.lines_length("abc123", message, 50)
        assert errors & Error.URL_FORMAT


class TestTemplateCheck:
    @pytest.fixture
    def cf_with_template(self, tmp_path):
        cf = CommitFormat()
        template_file = tmp_path / ".commit-format"
        template_file.write_text("""[header]
pattern = "^(fix: |feat: |doc: |ci: ).+$"

[body]
required = true

[footer]
pattern = "^(Signed-off-by: |Refs: ).+$"
""")
        cf.load_template(str(template_file))
        return cf

    def test_valid_commit(self, cf_with_template):
        message = "fix: repair bug\n\nFixed the issue.\n\nSigned-off-by: Author"
        errors = cf_with_template.template_check("abc123", message)
        assert errors == 0

    def test_invalid_header_pattern(self, cf_with_template):
        message = "broken: wrong prefix\n\nBody.\n\nSigned-off-by: Author"
        errors = cf_with_template.template_check("abc123", message)
        assert errors & Error.HEADER_PATTERN_MISMATCH

    def test_missing_blank_line_after_header(self, cf_with_template):
        message = "fix: bug\nNo blank line here.\n\nSigned-off-by: Author"
        assert cf_with_template.blank_line_check("abc123", message) == (
            Error.BLANK_LINE_MISSING
        )
        # The header pattern applies to the first line only.
        assert cf_with_template.template_check("abc123", message) == 0

    def test_header_pattern_matches_first_line_only(self, cf_with_template):
        message = "broken\nfix: looks valid\n\nBody.\n\nSigned-off-by: Author"
        errors = cf_with_template.template_check("abc123", message)
        assert errors & Error.HEADER_PATTERN_MISMATCH

    def test_empty_body(self, cf_with_template):
        message = "fix: bug\n\n\n\nSigned-off-by: Author"
        errors = cf_with_template.template_check("abc123", message)
        assert errors & Error.BODY_MISSING

    def test_missing_footer(self, cf_with_template):
        # Without a trailer block, the last body line is not taken as the footer.
        message = "fix: bug\n\nBody content here."
        errors = cf_with_template.template_check("abc123", message)
        assert errors == Error.FOOTER_MISSING

    def test_invalid_footer_pattern(self, cf_with_template):
        message = "fix: bug\n\nBody content.\n\nInvalid-footer: Author"
        errors = cf_with_template.template_check("abc123", message)
        assert errors & Error.FOOTER_PATTERN_MISMATCH

    def test_no_template_loaded(self):
        cf = CommitFormat()
        errors = cf.template_check("abc123", "any message")
        assert errors == 0


class TestLoadTemplate:
    def test_load_valid_template(self, tmp_path):
        cf = CommitFormat()
        template_file = tmp_path / ".commit-format"
        template_file.write_text('[header]\npattern = "^fix: .+$"\n')
        cf.load_template(str(template_file))
        assert cf.commit_template is not None
        assert cf.commit_template["header"]["pattern"] == "^fix: .+$"

    def test_load_unquoted_pattern_template(self, tmp_path):
        cf = CommitFormat()
        template_file = tmp_path / ".commit-format"
        template_file.write_text(
            "[header]\n"
            "pattern = ^(fix: |feat: |doc: |ci: ).+$\n\n"
            "[body]\n"
            "required = true\n\n"
            "[footer]\n"
            "pattern = ^(Signed-off-by: |Refs: ).+$\n"
        )

        cf.load_template(str(template_file))

        assert cf.commit_template is not None
        assert (
            cf.commit_template["header"]["pattern"] == "^(fix: |feat: |doc: |ci: ).+$"
        )
        assert cf.commit_template["footer"]["pattern"] == "^(Signed-off-by: |Refs: ).+$"

    def test_load_nonexistent_template(self, tmp_path):
        cf = CommitFormat()
        with pytest.raises(SystemExit) as exc_info:
            cf.load_template(str(tmp_path / "nonexistent"))
        assert exc_info.value.code == 2

    def test_lost_escape_in_basic_string_warns(self, tmp_path, capsys):
        cf = CommitFormat()
        template_file = tmp_path / ".commit-format"
        # In a TOML basic string, \b is a backspace, not a regex word boundary.
        template_file.write_text('[header]\npattern = "^(?!.*\\bwip\\b).+$"\n')
        cf.load_template(str(template_file))
        out = capsys.readouterr().out
        assert "Config 'header.pattern' contains control characters ('\\x08')" in out

    def test_literal_string_keeps_escapes(self, tmp_path, capsys):
        cf = CommitFormat()
        template_file = tmp_path / ".commit-format"
        template_file.write_text("[header]\npattern = '^(?!.*\\bwip\\b).+$'\n")
        cf.load_template(str(template_file))
        assert "control characters" not in capsys.readouterr().out
        assert cf.template_check("abc", "fix: wip display") == (
            Error.HEADER_PATTERN_MISMATCH
        )
        assert cf.template_check("abc", "fix: wipe display") == 0

    def test_tab_in_basic_string_does_not_warn(self, tmp_path, capsys):
        cf = CommitFormat()
        template_file = tmp_path / ".commit-format"
        template_file.write_text('[header]\npattern = "^fix:\\t.+$"\n')
        cf.load_template(str(template_file))
        assert "control characters" not in capsys.readouterr().out

    def test_invalid_escape_is_a_one_line_error(self, tmp_path, capsys):
        cf = CommitFormat()
        template_file = tmp_path / ".commit-format"
        # \d is not a valid escape in a TOML basic string.
        template_file.write_text('[header]\npattern = "^fix\\d+: .+$"\n')
        with pytest.raises(SystemExit) as exc_info:
            cf.load_template(str(template_file))
        assert exc_info.value.code == 2
        out = capsys.readouterr().out
        assert "not valid TOML" in out
        assert "(at line 2, column" in out
        assert "TOML literal strings" in out


class TestFindConfigFile:
    def test_find_in_current_dir(self, tmp_path, monkeypatch):
        config_file = tmp_path / ".commit-format"
        config_file.write_text("[header]\n")
        monkeypatch.chdir(tmp_path)
        result = find_config_file()
        assert result == ".commit-format"

    def test_find_toml_variant(self, tmp_path, monkeypatch):
        config_file = tmp_path / ".commit-format.toml"
        config_file.write_text("[header]\n")
        monkeypatch.chdir(tmp_path)
        result = find_config_file()
        assert result == ".commit-format.toml"

    def test_no_config_found(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        # Mock git to return failure (not in a git repo)
        monkeypatch.setattr(
            "subprocess.run",
            lambda *args, **kwargs: type(
                "Result", (), {"returncode": 1, "stdout": ""}
            )(),
        )
        result = find_config_file()
        assert result is None


class TestHighlightWordsInTxt:
    def test_highlight_single_word(self):
        cf = CommitFormat()
        result = cf.highlight_words_in_txt("hello world", ["world"])
        assert result == "hello \033[91mworld\033[0m"

    def test_highlight_multiple_words(self):
        cf = CommitFormat()
        result = cf.highlight_words_in_txt("foo bar baz", ["foo", "baz"])
        assert result == "\033[91mfoo\033[0m bar \033[91mbaz\033[0m"

    def test_no_words_to_highlight(self):
        cf = CommitFormat()
        result = cf.highlight_words_in_txt("hello world", [])
        assert result == "hello world"


class TestRemoveAnsiColorCodes:
    def test_remove_red(self):
        cf = CommitFormat()
        result = cf.remove_ansi_color_codes("\033[91mred text\033[0m")
        assert result == "red text"

    def test_no_codes(self):
        cf = CommitFormat()
        result = cf.remove_ansi_color_codes("plain text")
        assert result == "plain text"


class TestGetVersion:
    def test_returns_string(self):
        result = get_version()
        assert isinstance(result, str)
        assert len(result) > 0


class TestValidateTemplate:
    def test_valid_template(self):
        template = {
            "header": {"pattern": "^fix: "},
            "body": {"required": True},
            "footer": {"pattern": "^Signed-off-by: "},
        }
        assert not validate_template(template)

    def test_unknown_key_suggests_closest(self):
        problems = validate_template({"body": {"requird": True}})
        assert problems == ["unknown key 'body.requird', did you mean 'required'?"]

    def test_unknown_key_without_suggestion(self):
        problems = validate_template({"header": {"blank_line_after_header": True}})
        assert problems == ["unknown key 'header.blank_line_after_header'"]

    def test_unknown_section(self):
        problems = validate_template({"headr": {"pattern": "x"}})
        assert problems == ["unknown section [headr], did you mean 'header'?"]

    def test_wrong_type(self):
        problems = validate_template({"body": {"required": "yes"}})
        assert problems == ["'body.required' must be a bool, got 'yes'"]

    def test_section_must_be_a_table(self):
        assert validate_template({"header": "x"}) == [
            "'header' must be a section: [header]"
        ]

    def test_invalid_regex(self):
        problems = validate_template({"footer": {"pattern": "^(Signed-off-by: "}})
        assert len(problems) == 1
        assert problems[0].startswith("'footer.pattern' is not a valid regex:")

    def test_all_problems_reported(self):
        problems = validate_template(
            {"header": {"pattern": "("}, "body": {"requird": True}}
        )
        assert len(problems) == 2

    def test_load_template_exits_on_problems(self, tmp_path, capsys):
        cf = CommitFormat()
        template_file = tmp_path / ".commit-format"
        template_file.write_text("[header]\npattern = '('\n")
        with pytest.raises(SystemExit) as exc_info:
            cf.load_template(str(template_file))
        assert exc_info.value.code == 2
        assert "'header.pattern' is not a valid regex" in capsys.readouterr().out


class TestBlankLineCheck:
    def test_subject_only(self):
        assert CommitFormat().blank_line_check("abc", "fix: a") == 0

    def test_blank_line_present(self):
        assert CommitFormat().blank_line_check("abc", "fix: a\n\nbody") == 0

    def test_whitespace_only_line_counts_as_blank(self):
        assert CommitFormat().blank_line_check("abc", "fix: a\n  \nbody") == 0

    def test_blank_line_missing(self):
        message = "fix: a\nbody\n\nmore\n\nSigned-off-by: A <a@b.c>"
        assert CommitFormat().blank_line_check("abc", message) == (
            Error.BLANK_LINE_MISSING
        )

    def test_single_line_opt_out(self, tmp_path):
        cf = CommitFormat()
        template_file = tmp_path / ".commit-format"
        template_file.write_text("[header]\nsingle_line = false\n")
        cf.load_template(str(template_file))
        assert cf.single_line_subject() is False


class TestTrailers:
    @pytest.fixture
    def cf_with_trailer_rules(self, tmp_path):
        cf = CommitFormat()
        template_file = tmp_path / ".commit-format"
        template_file.write_text("""[body]
required = true

[footer]
required = ["Signed-off-by"]
last = "Signed-off-by"
forbidden = ["Co-Authored-By"]

[footer.patterns]
"Signed-off-by" = '''^[^<>]+ <[^@\\s<>]+@[^@\\s<>]+>$'''
"Assisted-by" = '''^[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+( \\S+)*$'''
""")
        cf.load_template(str(template_file))
        return cf

    def test_parse_trailers(self):
        message = (
            "fix: a\n\nBody.\n\nAssisted-by: Claude:claude-opus-5-5\n"
            "Signed-off-by: A <a@b.c>"
        )
        assert CommitFormat().parse_trailers(message) == [
            ("Assisted-by", "Claude:claude-opus-5-5"),
            ("Signed-off-by", "A <a@b.c>"),
        ]

    def test_no_trailers_in_prose(self):
        assert not CommitFormat().parse_trailers("fix: a\n\nJust a sentence.")

    def test_subject_is_never_a_trailer(self):
        assert not CommitFormat().parse_trailers("Signed-off-by: A <a@b.c>")

    def test_valid_message(self, cf_with_trailer_rules):
        message = (
            "fix: a\n\nBody.\n\nAssisted-by: Claude:claude-opus-5-5\n"
            "Signed-off-by: A <a@b.c>"
        )
        assert cf_with_trailer_rules.template_check("abc", message) == 0

    def test_missing_sign_off(self, cf_with_trailer_rules, capsys):
        message = "fix: a\n\nBody text."
        errors = cf_with_trailer_rules.template_check("abc", message)
        assert errors == Error.TRAILER_MISSING
        assert "missing trailer Signed-off-by" in capsys.readouterr().out

    def test_forbidden_trailer(self, cf_with_trailer_rules, capsys):
        message = (
            "fix: a\n\nBody.\n\nCo-authored-by: Bot <bot@b.c>\nSigned-off-by: A <a@b.c>"
        )
        errors = cf_with_trailer_rules.template_check("abc", message)
        assert errors == Error.TRAILER_FORBIDDEN
        assert "forbidden trailer Co-Authored-By" in capsys.readouterr().out

    def test_malformed_trailer_value(self, cf_with_trailer_rules):
        message = "fix: a\n\nBody.\n\nAssisted-by: Claude\nSigned-off-by: A <a@b.c>"
        errors = cf_with_trailer_rules.template_check("abc", message)
        assert errors == Error.TRAILER_PATTERN_MISMATCH

    def test_sign_off_not_last(self, cf_with_trailer_rules):
        message = (
            "fix: a\n\nBody.\n\nSigned-off-by: A <a@b.c>\n"
            "Assisted-by: Claude:claude-opus-5-5"
        )
        errors = cf_with_trailer_rules.template_check("abc", message)
        assert errors == Error.TRAILER_NOT_LAST

    def test_subject_and_trailers_only_has_no_body(self, cf_with_trailer_rules):
        message = "fix: a\n\nSigned-off-by: A <a@b.c>"
        errors = cf_with_trailer_rules.template_check("abc", message)
        assert errors == Error.BODY_MISSING

    def test_trailers_are_not_body_without_footer_rules(self, tmp_path):
        cf = CommitFormat()
        template_file = tmp_path / ".commit-format"
        template_file.write_text("[body]\nrequired = true\n")
        cf.load_template(str(template_file))
        message = "fix: a\n\nSigned-off-by: A <a@b.c>"
        assert cf.template_check("abc", message) == Error.BODY_MISSING

    def test_non_trailer_lines_of_the_block_stay_in_body(self):
        message = "fix: a\n\nBody text.\nSigned-off-by: A <a@b.c>"
        header, body, footer, _ = CommitFormat().split_message(message)
        assert header == "fix: a"
        assert body == ["", "Body text."]
        assert footer == "Signed-off-by: A <a@b.c>"

    def test_validate_trailer_keys(self):
        template = {
            "footer": {
                "required": ["Signed-off-by", 3],
                "last": "Signed-off-by",
                "patterns": {"Signed-off-by": "(", "Assisted-by": 1},
            }
        }
        problems = validate_template(template)
        assert problems == [
            "'footer.required' must be a list of strings, got ['Signed-off-by', 3]",
            (
                "'footer.patterns.Signed-off-by' is not a valid regex: "
                "missing ), unterminated subpattern at position 0"
            ),
            "'footer.patterns.Assisted-by' must be a str, got 1",
        ]


class TestColors:
    @pytest.fixture(autouse=True)
    def restore_colors(self):
        yield
        configure_colors("always")

    def test_always(self, monkeypatch):
        monkeypatch.setenv("NO_COLOR", "1")
        configure_colors("always")
        assert paint(RED, "x") == f"{RED}x{RESET}"

    def test_never(self):
        configure_colors("never")
        assert paint(RED, "x") == "x"

    def test_auto_on_a_terminal(self, monkeypatch):
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.setattr("sys.stdout.isatty", lambda: True)
        configure_colors("auto")
        assert colors_enabled() is True

    def test_auto_when_piped(self, monkeypatch):
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.setattr("sys.stdout.isatty", lambda: False)
        configure_colors("auto")
        assert colors_enabled() is False

    def test_auto_with_no_color(self, monkeypatch):
        monkeypatch.setenv("NO_COLOR", "1")
        monkeypatch.setattr("sys.stdout.isatty", lambda: True)
        configure_colors("auto")
        assert colors_enabled() is False

    def test_auto_with_empty_no_color(self, monkeypatch):
        # NO_COLOR only applies when set to a non-empty value.
        monkeypatch.setenv("NO_COLOR", "")
        monkeypatch.setattr("sys.stdout.isatty", lambda: True)
        configure_colors("auto")
        assert colors_enabled() is True

    def test_highlight_without_colors(self):
        configure_colors("never")
        cf = CommitFormat()
        assert cf.highlight_words_in_txt("a typo here", ["typo"]) == "a typo here"


class TestParseCodespellOutput:
    def test_findings(self):
        output = (
            "/tmp/x/COMMIT_MSG:3: dependancies ==> dependencies\n"
            "/tmp/x/COMMIT_MSG:4: verison ==> version\n"
        )
        assert parse_codespell_output(output) == [
            ("/tmp/x/COMMIT_MSG", 3, "dependancies", "dependencies"),
            ("/tmp/x/COMMIT_MSG", 4, "verison", "version"),
        ]

    def test_several_fixes_and_reason(self):
        output = (
            "MSG:2: clas ==> class, disabled because of name clash in c++\n"
            "MSG:5: thier ==> their, there\n"
        )
        assert parse_codespell_output(output) == [
            ("MSG", 2, "clas", "class, disabled because of name clash in c++"),
            ("MSG", 5, "thier", "their, there"),
        ]

    def test_path_with_colon(self):
        output = "C:\\Temp\\COMMIT_MSG:7: teh ==> the\n"
        assert parse_codespell_output(output) == [
            ("C:\\Temp\\COMMIT_MSG", 7, "teh", "the")
        ]

    def test_other_lines_are_ignored(self):
        output = "WARNING: something\n\nMSG:1: teh ==> the\nsummary line\n"
        assert parse_codespell_output(output) == [("MSG", 1, "teh", "the")]

    def test_empty_output(self):
        assert not parse_codespell_output("")


class TestRunCodespell:
    def test_codespell_failure_is_an_error(self, monkeypatch, capsys):
        def fake_run(*_args, **_kwargs):
            return subprocess.CompletedProcess([], 2, "", "unrecognized option")

        monkeypatch.setattr("subprocess.run", fake_run)
        with pytest.raises(SystemExit) as exc_info:
            CommitFormat().run_codespell("fix: a")
        assert exc_info.value.code == 2
        out = capsys.readouterr().out
        assert "codespell failed (exit code 2): unrecognized option" in out

    def test_findings_with_line_numbers(self, monkeypatch):
        def fake_run(args, **_kwargs):
            # codespell gets the directory and reports the file inside it.
            return subprocess.CompletedProcess(
                args, 65, f"{args[-1]}/COMMIT_MSG_0:3: teh ==> the\n", ""
            )

        monkeypatch.setattr("subprocess.run", fake_run)
        assert CommitFormat().run_codespell("fix: a\n\nteh") == [(3, "teh", "the")]


class TestHighlightFindings:
    @pytest.fixture(autouse=True)
    def colors_on(self):
        configure_colors("always")

    def test_repeated_word_on_several_lines(self):
        message = "fix: a\n\nanother verison here\nthe venv verison too"
        findings = [(3, "verison", "version"), (4, "verison", "version")]
        assert highlight_findings(message, findings) == (
            f"fix: a\n\nanother {RED}verison{RESET} here\n"
            f"the venv {RED}verison{RESET} too"
        )

    def test_repeated_word_on_one_line(self):
        message = "teh cat and teh dog"
        findings = [(1, "teh", "the"), (1, "teh", "the")]
        assert highlight_findings(message, findings) == (
            f"{RED}teh{RESET} cat and {RED}teh{RESET} dog"
        )

    def test_whole_words_only(self):
        message = "teh tehran"
        assert highlight_findings(message, [(1, "teh", "the")]) == (
            f"{RED}teh{RESET} tehran"
        )

    def test_only_reported_lines(self):
        message = "teh\nteh"
        assert highlight_findings(message, [(2, "teh", "the")]) == (
            f"teh\n{RED}teh{RESET}"
        )

    def test_line_out_of_range_is_ignored(self):
        assert highlight_findings("fix: a", [(9, "teh", "the")]) == "fix: a"


class TestSpellingOptions:
    def test_codespell_args(self, tmp_path):
        (tmp_path / "rc").write_text("[codespell]\n")
        (tmp_path / "dict.txt").write_text("mendatory->mandatory\n")
        (tmp_path / "ignore.txt").write_text("teh\n")
        template_file = tmp_path / ".commit-format.toml"
        template_file.write_text(
            "[spelling]\n"
            "config = 'rc'\n"
            "builtin = 'clear,rare'\n"
            "dictionary = 'dict.txt'\n"
            "ignore_words = ['ignore.txt']\n"
            "ignore_words_list = ['foo', 'bar']\n"
        )
        cf = CommitFormat()
        cf.load_template(str(template_file))
        assert cf.codespell_args() == [
            "--config",
            str(tmp_path / "rc"),
            "--builtin",
            "clear,rare",
            "--dictionary",
            "-",
            "--dictionary",
            str(tmp_path / "dict.txt"),
            "--ignore-words",
            str(tmp_path / "ignore.txt"),
            "--ignore-words-list",
            "foo,bar",
        ]

    def test_no_spelling_section(self):
        assert not CommitFormat().codespell_args()

    def test_missing_file(self, tmp_path):
        (tmp_path / "here.txt").write_text("teh->the\n")
        problems = validate_template(
            {"spelling": {"dictionary": ["here.txt", "missing.txt"]}}, str(tmp_path)
        )
        assert problems == ["'spelling.dictionary': file not found: missing.txt"]

    def test_wrong_type(self):
        problems = validate_template({"spelling": {"dictionary": 3}})
        assert problems == ["'spelling.dictionary' must be a str or list, got 3"]


class TestRunCodespellMany:
    def test_findings_are_mapped_to_messages(self, monkeypatch):
        calls = []

        def fake_run(args, **_kwargs):
            calls.append(args)
            directory = args[-1]
            return subprocess.CompletedProcess(
                args,
                65,
                f"{directory}/COMMIT_MSG_2:1: teh ==> the\n"
                f"{directory}/COMMIT_MSG_0:3: verison ==> version\n",
                "",
            )

        monkeypatch.setattr("subprocess.run", fake_run)
        findings = CommitFormat().run_codespell_many(["a", "b", "c"])
        assert findings == [[(3, "verison", "version")], [], [(1, "teh", "the")]]
        assert len(calls) == 1


class TestReporters:
    def test_compact_line(self):
        finding = Finding("abc1234", "line-length", "line exceeds 72 chars limit", 3)
        assert compact_line(finding) == (
            "abc1234:3: line-length: line exceeds 72 chars limit"
        )

    def test_compact_line_without_line(self):
        finding = Finding("abc1234", "body-missing", "commit body is empty")
        assert compact_line(finding) == "abc1234: body-missing: commit body is empty"

    def test_github_annotation(self):
        finding = Finding("abc1234", "trailer-forbidden", "forbidden trailer X", 5)
        assert github_annotation(finding) == (
            "::error title=commit-format%3A trailer-forbidden::"
            "Commit abc1234, line 5: forbidden trailer X"
        )

    def test_github_annotation_escaping(self):
        finding = Finding("abc", "spelling-mistakes", "100% wrong\nnext")
        assert github_annotation(finding) == (
            "::error title=commit-format%3A spelling-mistakes::"
            "Commit abc: 100%25 wrong%0Anext"
        )

    def test_text_output_records_findings(self):
        cf = CommitFormat()
        cf.blank_line_check("abc", "fix: a\nbody")
        assert cf.findings == [
            Finding(
                "abc",
                "blank-line-after-subject",
                "missing blank line after the subject",
                2,
            )
        ]
