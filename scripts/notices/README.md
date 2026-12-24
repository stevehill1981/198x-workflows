# Notices the packages leave out

`third_party_notices.py` reads each library's notice from its own source
package. Some projects have a licence but leave the file out of the package, so
copies from their repositories are here. The script's `LEFT_OUT` table says
which file belongs to which project.

- `objc2.txt`, `profiling.txt`, `rspirv.txt`, `gilrs.txt`, `dasp.txt`: from each
  project's repository, December 2026.
- `dispatch.txt`: the project declares the MIT licence but publishes no notice.
  This is the standard text with its author's name.
- `program.txt`: the Rust standard library and the controller mappings built into
  `gilrs`, which every emulator contains.
