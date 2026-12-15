# Record the short terminal demo: vhs docs/demos/quickstart.tape
#
# VHS (charmbracelet/vhs) is not installed in the environment this card was
# generated in, so only the static card exists so far. The tape is kept here so a
# recording is one command away and reproducible, rather than a one-off capture.
#
# The full test suite takes about two minutes, so it is deliberately not in the
# recording; the README states the suite's real result instead.

Output .github/assets/demo-quickstart.gif
Set Theme "Catppuccin Frappe"
Set FontSize 20
Set Width 1200
Set Height 420
Set Padding 24
Set TypingSpeed 45ms

Type "bendeda --version"
Enter
Sleep 900ms

Type "bendeda validate --all"
Enter
Sleep 1200ms

Type "bendeda --help"
Enter
Sleep 1200ms
