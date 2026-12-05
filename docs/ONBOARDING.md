# Onboarding a new repo

The healer works with any git-based app that meets the prerequisites below. You only write a
target file. No healer code changes are needed.

## Prerequisites (the app must have these)

1. A git repository with at least one commit.
2. A start command that runs without prompts.
3. A health URL that returns HTTP 200 when the app is ready.
4. A test command that exits with 0 when everything passes. Any runner works.
5. Errors visible in the app's output (stdout and stderr). Pick patterns that match them.
6. Dependencies installable by one command (put that command in `setup_cmd` if needed).

## Steps

1. Copy `targets/template.toml` to `targets/<name>.toml` and fill in the values.
2. Put the model key in an env file, and point `env_file` at it. Keep it out of the repo.
3. Run the pre-flight check:

   ```
   python -m healer check targets/<name>.toml
   ```

   Every line must be OK. The check runs setup, records the baseline test failures, starts
   the app in a throwaway checkout, and checks its health. It never changes your repo.
4. Start the healer:

   ```
   python -m healer run targets/<name>.toml
   ```

5. Open the dashboard at `http://127.0.0.1:<dashboard_port>/`.

## Choosing the right settings

| Your app | Set |
|---|---|
| pytest | defaults |
| unittest | `failure_pattern = '^(?:FAIL\|ERROR): (\S+) \('` |
| Runner that prints no per-test names | `failure_pattern = '(?!)'`. The exit code decides. |
| Node, Go, Java, etc. | `test_cmd`, `failure_pattern` for that runner, `allowed_paths` for its source files, `setup_cmd` for dependencies |
| Uses `.env` at runtime | `copy_into_live = [".env"]` |

## What the healer will not do

- It will not edit tests or files matching `denied_paths`.
- It will not change data, migrations, or secrets.
- It will not push or merge. Healed code lives on `heal/*` branches in your repo.

## Verified so far

- The same healing test passes with three setups: pytest, unittest, and a runner that
  reports only an exit code.
- The calc app passes the pre-flight check.
- Not verified: Node, Go, Java, or any other stack. Run `check` on a new one before trusting it.
