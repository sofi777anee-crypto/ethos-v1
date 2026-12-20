# Third-party runtime notices

The local ARM64 runtime includes these binaries:

- **PRoot 5.1.107.105**, from the Termux PRoot package. PRoot is licensed under
  GPL-2.0-or-later. Source: <https://github.com/termux/proot>.
- **talloc 2.5.0**, from the Termux package. Licensed under GPL-3.0-or-later.
  Source: <https://github.com/samba-team/samba/tree/master/lib/talloc>.
- **libandroid-shmem 0.7**, from the Termux package. Licensed under the
  3-clause BSD license. Source: <https://github.com/termux/libandroid-shmem>.

The PRoot executable and libraries are unmodified copies from the Android
ARM64 Termux package set. The corresponding license texts and source are
available from the linked projects and the Termux package repository.

At first local start, the app downloads Ubuntu Base 24.04.5 for ARM64 directly
from Ubuntu CD images and verifies it against Ubuntu's published SHA-256 list.
Ubuntu is distributed under its component-specific free software licenses.
