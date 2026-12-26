# Contributing to Meross RGB Bulb Cycle

Thanks for helping! Bug reports, ideas and pull requests are all welcome.

## Reporting a bug or suggesting a feature

Open an [issue](https://github.com/mttfntn/meross-rgb-bulb-cycle/issues/new/choose) and pick a form:

- **Bug report:** say which version (first line in the program's window), which system, which lights,
  and what happened. **Remove your email address** from anything you paste.
- **Feature request:** describe what you're trying to do, not only the solution you have in mind.

Reports about lights other than the MSL120DA are welcome even when everything works. First, check
whether someone has already opened an issue for the same thing, and read the README's
[troubleshooting](https://github.com/mttfntn/meross-rgb-bulb-cycle#troubleshooting) and
[known limits](https://github.com/mttfntn/meross-rgb-bulb-cycle#known-limits). Security problems go
through [SECURITY.md](SECURITY.md), not public issues.

## Changing the code

[HANDOVER.md](HANDOVER.md) explains how the project is organized and the pitfalls already found.
Read it before a larger change.

1. **Fork** the repository and create a branch for your change.
2. Open `demo.bat` (Windows) or `demo.command` (macOS) once: it creates `.venv` with the libraries.
   You don't need lights or an account.
3. Run the tests from the repository root with `.venv\Scripts\python` (Windows) or
   `.venv/bin/python` (macOS):

   ```
   python tests/test_cycle.py
   python tests/test_remote.py
   python tests/test_tray.py
   python tests/test_package.py
   python tests/test_windows.py      (Windows)
   python tests/test_mac.py          (macOS)
   ```

   Expected: only lines starting with `OK` or `Skipped`, apart from a few messages of the program.
4. **If you fix a bug,** add a test that fails without your fix.
5. **Try it by hand** with the demo if you change a panel, and with real lights if you change what is
   sent to them.
6. **Open a pull request.** The template has a short checklist. CI runs the tests on Windows and macOS.

### Style

- Plain Python, HTML, CSS and JavaScript, with no build step and as few libraries as possible.
- The cycle never uses the Meross cloud.
- Comments must say what the code does; check them when you change the code.
- Keep commits small, with messages that explain what changed and how you checked it.

## License

This project is GPL-3.0-or-later. By contributing, you agree that your contribution is released under
the same license.
