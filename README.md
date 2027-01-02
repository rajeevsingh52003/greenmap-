# Agent for Git Commits

A small command-line tool that looks at the unfinished work in your projects and
shows how it could be split into clean, safe commits.

The preview changes nothing. The `commit` command makes the commits, but it asks you
before each one. The tool never pushes, and never edits your files.

## What it does

- Checks that each folder is its own git repo with an `origin` remote
- Blocks `.env` files, credentials, build output and files over 10 MB
- Scans changed files for likely secrets, and reports the line but never the secret
- Checks the staged version too, because that is what git would commit
- Groups changes by type and folder, and suggests a message for each commit
- Shows how many lines each commit adds and removes
- Makes the commits with `commit`, asking before each one
- Finds the command that runs the project's tests, and runs it if you add `--test`

The secret scan uses a few simple patterns. It can miss secrets, so still review
your changes.

## Run it

You need Python 3.10 or newer and Git. There is nothing else to install.

```
python -m commit_agent path/to/project
python -m commit_agent project1 project2 --email you@example.com
```

Example output:

```
== my-app
1. feat: add 2 files in src (+58 -0)
     added: src/cart.py
     added: src/checkout.py
2. docs: update README.md (+4 -1)
     modified: README.md
Blocked:
     .env (environment file)
Test command: python -m pytest
```

`+58 -0` means 58 lines added and none removed since the last commit. Images and
other binary files have no lines, so they are counted apart: `(+58 -0, 1 binary)`.

### Make the commits

```
python -m commit_agent commit path/to/project
```

```
== my-app
Blocked:
     .env (environment file)
1. feat: add 2 files in src (+58 -0)
     added: src/cart.py
     added: src/checkout.py
Make this commit? [y/N/q] y
Committed 3f2a9c1.
```

Type `y` to make the commit, `n` (or just Enter) to skip it, or `q` to stop.

- Files are committed as they are on disk, even if a different copy is staged.
- Just before each commit, the exact content is scanned again, in case a file
  changed while you were reading.
- Only the files listed are committed. Anything else you staged stays staged.
- If a commit is refused, for example by a git hook, your staged files stay as they
  were and the exit code is 1.
- It will not commit in the middle of a merge, rebase, cherry-pick or revert.
- `--email` and `--config` work here too. For a folder that is itself called
  `commit`, type `./commit`.

### Staged files

`git add` saves a copy of the file as it is at that moment. If you stage a file
with a password in it and then remove the password, the staged copy still has it:

```
Blocked:
     app.py (possible hard-coded secret on line 3 of the staged version)
```

Run `git add app.py` again to replace the staged copy with the clean one.

### Test command

The preview looks at the files in the project's top folder to find the command
that runs its tests:

| Project | What it looks for | Command |
| --- | --- | --- |
| Python | `pytest` in the project files, or a `conftest.py` | `python -m pytest` |
| Python | Other `test_*.py` files | `python -m unittest` |
| Node | A `test` script in `package.json` | `npm test`, `yarn test` or `pnpm test` |
| Gradle | `build.gradle` or `settings.gradle` (also `.kts`) | `./gradlew test`, or `gradle test` without a wrapper |

A project that mixes languages gets one line for each. If nothing is found, the
line is left out. Projects inside subfolders are not searched.

### Run the project's tests

Add `--test` to run those commands and see the result next to each one:

```
python -m commit_agent path/to/project --test
```

```
Test command: python -m pytest (passed, 3.2s)
```

The result is `passed`, `failed`, `no tests ran`, `timed out` (after 10 minutes)
or `could not start` (the program is not installed). The exit code is 1 unless
every result is `passed` or `no tests ran`.

- This runs the project's own code, so only use it on projects you trust. Without
  `--test`, no project code is run.
- The tests use the files on disk, including any that are blocked or not staged.
- The test output is not shown, because logs can contain secrets. If the tests
  fail, run the command yourself to see why.

### Config file

To avoid typing the same folders each time, list them in a file such as
`commit-agent.json`:

```json
{
  "email": "you@example.com",
  "repos": ["project1", "~/code/project2"]
}
```

```
python -m commit_agent --config commit-agent.json
```

Both settings are optional. Relative paths start at the config file's folder.
Folders or an `--email` typed on the command line replace the ones in the file.
This repo's `.gitignore` skips `commit-agent.json`, because it holds your email.

### Ignore false alarms

If a file is blocked but you know it is safe, such as a fake key used in tests,
list it in a file called `.commitagentignore` at the top of that project:

```
# Fake certificates for the tests
tests/certs/
tests/*.pem
docs/setup.md
```

- Each path starts at the project's top folder
- `*` matches any text inside one folder or file name, but not across a `/`
- A path ending in `/` covers everything inside that folder

The file is then planned as normal, but the preview still lists it under
"Allowed by .commitagentignore" with the reason. A match turns off every warning
for that file, so keep the list short. Files over 10 MB always stay blocked.

### JSON output

Add `--json` to get the same preview in a form other programs can read:

```
python -m commit_agent path/to/project --json
```

```json
[
  {
    "repo": "path/to/project",
    "name": "project",
    "commits": [
      {
        "message": "docs: update README.md",
        "lines_added": 4,
        "lines_removed": 1,
        "files": [
          {
            "status": "modified",
            "path": "README.md",
            "lines_added": 4,
            "lines_removed": 1
          }
        ]
      }
    ],
    "blocked": [
      {"status": "added", "path": ".env", "reason": "environment file"}
    ],
    "allowed": [],
    "test_commands": ["python -m pytest"],
    "test_results": []
  }
]
```

The output is always one list with one entry per project. A project that was
skipped has only `repo` and `error`, and the exit code is 1. The line counts of a
binary file are `null`. With `--test`, `test_results` has one entry per command:

```json
{"command": "python -m pytest", "status": "passed", "exit_code": 0, "seconds": 3.2}
```

`exit_code` is `null` if the tests timed out or could not start.

## Run the tests

```
python -m unittest
```

See [ROADMAP.md](ROADMAP.md) for what comes next.
