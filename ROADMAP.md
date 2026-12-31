# Roadmap

Each item is small enough to build and test in one sitting. Work from the top.

- [x] Add `--json` output to the preview
- [x] Read the list of repos and the email from a config file
- [x] Let a project ignore known false alarms with `.commitagentignore`
- [x] Scan staged content as well as the files on disk
- [x] Show added and removed line counts for each planned commit
- [x] Detect a project's test command (Python, Node, Gradle)
- [ ] Run the tests and show the result in the preview
- [ ] Add a `commit` command that asks before making each commit
- [ ] Let the user edit a suggested message before committing
- [ ] Warn when the local branch is behind the remote
- [ ] Add a `push` command that never force-pushes
- [ ] Write a daily summary as Markdown
- [ ] Run the tests on every push with GitHub Actions
- [ ] Optional: suggest better messages with an AI model
