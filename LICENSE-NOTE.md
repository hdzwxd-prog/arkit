# License note

arkit is licensed under the **PolyForm Noncommercial License 1.0.0** ([LICENSE.md](LICENSE.md)): you may use,
modify and share it for any noncommercial purpose, including research at universities and public institutes.
**Commercial use is not permitted**; ask the author for a separate license. Because of that restriction this is
source-available software, not "open source" in the OSI sense. This note is a summary; LICENSE.md is what counts.

What is and is not in the kit:

- **No paper text and no PDFs.** The kit ships no published article, no extracted full text and no page
  images. Capabilities that learn a journal's style (the domain pack) work on PDFs that *you* place in your
  project's `domain/exemplars/`; you are responsible for having the right to use them, and they stay on your
  machine. The packager (`tools/make_zip.py`) refuses to include `*.pdf`.
- **Bibliographic metadata** (titles, years, venues, DOIs) may appear in domain packs and cards. Abstracts
  and full text are fetched at run time from open sources (OpenAlex, open-access links) into your project,
  not distributed with the kit.
- **LaTeX templates** under `src/arkit/latex/templates/` are minimal skeletons written for this kit, plus
  small style helpers under `src/arkit/latex/pub/`. They load the publishers' own classes (for example
  `IEEEtran`, `elsarticle`, AIAA's class) from your TeX installation when present; those classes are not
  included and keep their own licenses. Check your target journal's current author kit before submitting.
- **Third-party Python packages** are optional and installed by you from PyPI under their own licenses:
  PyMuPDF (AGPL-3.0 or commercial — relevant if you redistribute a product that includes it), NumPy (BSD),
  Matplotlib (PSF-based). The arkit core imports none of them.
- **Agent CLIs** (Claude Code, Codex, Antigravity) are not included. arkit starts the ones you installed and
  logged in to; your use of them is governed by your agreements with their providers, including what those
  providers allow for automated, unattended use and what they do with the content you send.

Research produced with the kit is yours, and so is the responsibility for it: check every result, citation
and claim before it leaves your hands, and follow your venue's rules on disclosing AI assistance.
