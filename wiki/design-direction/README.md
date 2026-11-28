# Traen design direction and image library

The approved design direction for Traen and the material that supports it. The written brief
governs; everything else here illustrates or measures it. How the app applies it is
[UI/UX](../ui-ux.md).

- [Design brief](traen-design-direction.txt): the intended balance of precise training
  information, editorial photography, sculpted composition and calm product clarity. Its section
  "Judging the result" names the qualities a screen is judged by. The typography, colour, spacing and
  component decisions it left open were made on 2026-10-03 ("C tuned") and live in
  `web/src/lib/tokens.css`.
  **The brief predates the final design.** Where it places a coach in the interface ("access to
  the coach", "Coaching within the interface", a contextual conversation on a chart), read: the
  plan's own words (a session's purpose and notes) and the athlete's check-ins with their Claude,
  beside the object they are about. There is no in-app coach and no chat ([decisions](../decisions.md) D3).
- [Image catalog](../../scripts/images/catalog.json): the 74 pictures the app can show, with filenames,
  tags, suggested alt text, casting intent and each master's `bytes` and `sha256`.
  `scripts/images/renditions.py` reads it to write the app's bundled renditions;
  `tests/traen/scripts/test_image_renditions.py` checks them. The masters themselves are not in the
  repository ("Where the masters are", below).
- [Evaluation](evaluation/): the [UX requirements](evaluation/ux-requirements.md) and the
  [feature inventory](evaluation/feature-inventory.md), whose `UX-` and `FEAT-` labels code and
  tests cite.

## The image library

74 photographic masters made with an image model for the Traen interface. All athletes and scenes
are fictional; they are not photographs of Traen users, records of actual sessions, testimonials or
instructions for exercise technique. Since 2026-11-22 they follow the owner's revised direction
(the brief's casting paragraph): sporty adults aged 25–40 from a wide range of backgrounds, 40
women and 26 men across the 66 people shown, absorbed in the training and never posed. Every
picture is a light-silver black-and-white photograph with exactly one small item in a muted tone
of the accent orange (`--accent`): a cap, shorts, a helmet, a frame, a swim cap, a mat, a buoy. The sport and
the training situation stay the main subject.

- **41 landscape images**, 1536 × 1024 PNGs (3:2): running 13, cycling 10, swimming 7, nature and
  training venues 8, strength and recovery 3. 31 of them show people; the other 10 are venues and
  equipment. They serve the app's wide crops.
- **33 portrait session photos**, 1024 × 1536 PNGs (2:3), one athlete each (20 women, 13 men),
  catalog ids 48–80, named sport-type-place-casting: running 8 and cycling 8 (endurance, recovery,
  tempo, threshold, VO2max, sprint, long, hills), swimming 9 (the same less hills, plus technique
  and open water), strength 5 (full body, upper body, lower body, core, mobility), yoga 3 (flow,
  low lunge, child's pose). The app picks one for a session by its sport and type
  (`web/src/lib/photos.js`) for the session card's tall, curved crop.
- **Provenance:** every master was generated on 2026-11-22 with Codex's built-in image_gen,
  one call per picture, from a prompt built by `casting.py` (the casting table: each picture's
  people, scene and orange item, and the one style block); `casting.py` and the prompts are with
  the masters. The earlier, colour library (2026-10-03, with its generation files) stays in the
  owner's `traen-exports\design-masters` folder and in git history.
- **Using them:** choose an image relevant to the sport, session, conditions or purpose; use a
  venue or equipment image when a person would add unnecessary attention. Inspect each mobile crop
  so the subject, bicycle or equipment stays legible. Keep the masters and serve renditions. A
  decorative image takes empty alt text; the catalog's alt text is for images that convey content.

## Where the masters are

The PNG masters (about 80 MB) are not in the repository, so no checkout or worktree carries
them. The owner keeps the current set on the primary PC in the folder
`traen-exports\design-masters-2026-11-22`, with `casting.py`, the prompts and a `README.txt` naming
the pull request whose catalog lists them; that folder is their only copy, so a lost one is regenerated
from its prompt rather than restored. The earlier colour library (2026-10-03) stays in
`traen-exports\design-masters`, and git history keeps a copy of each of its pictures:
`git show d5f370f5b:wiki/overall-project/project-framework/design-direction/image-library/<file>`.

To regenerate the renditions, pass the folder:
`python scripts/images/renditions.py --library <folder>`. The script checks every master against
the catalog's `sha256` before it writes anything, and re-encodes every rendition (another Pillow
build writes other bytes). `--index` and `--check` need no masters. To drop a picture without
re-encoding the rest, remove its catalog and manifest entries and its rendition files, then run
`--index`.
