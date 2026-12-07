# Mirror of the MSP430 GCC Support Files by Texas Instruments

This repository is an **unofficial mirror** of the *MSP430 GCC support files*
(device header files, linker scripts and `devices.csv`) published by
[Texas Instruments](https://www.ti.com/tool/MSP430-GCC-OPENSOURCE) as part of
their MSP430-GCC releases.

**All support files were written and released by Texas Instruments.** The
maintainers of this repository did not contribute to them. This repository
only makes them available as a git history: you can see what changed
between releases, and you can fetch a specific version without TI's download
pages. It is not affiliated with or endorsed by Texas Instruments.

## Branches

| Branch   | Content                                                    |
|----------|------------------------------------------------------------|
| `mirror` | The support files exactly as released by TI, nothing else  |
| `main`   | `mirror` + README + tooling + possible bug fixes           |

### `mirror`

Each commit on `mirror` contains exactly the content of one support files
zip archive published by TI, byte for byte, with one exception: the top level
folder of the zip archive (e.g. `msp430-gcc-support-files/` or `GCC_RH/`),
which differs between releases, is stripped. Version 1.200 is the exception:
it was not published as zip archive and contains the files installed by the
Code Composer Studio 7.2.0 installer instead (see
[Importing version 1.200](#importing-version-1200)).

Each commit is tagged `v<version>` with the version of the support files. The
commit date is the release date (see [releases.json](#releasesjson)). The commit
message links to the TI release page and to the download it was created from
(the zip archive, or for version 1.200 the installer), along with the
download's MD5 checksum, and contains TI's release notes for that version from
[`upstream/CHANGELOG.md`](upstream/CHANGELOG.md).

This branch should not be touched by hand; instead, commits are generated from
the script in `tools/update-mirror.py` in the `main` branch. The only exception
is version 1.200, which has to be imported by hand.

### `main`

This branch contains the tooling needed to update the `mirror` branch, this
`README.md`, TI's release notes sorted by mirrored version in
[`upstream/CHANGELOG.md`](upstream/CHANGELOG.md), and may contain downstream
fixes, or to continue shipping header files for obsolete parts in case upstream
release may drop them.

The idea is to keep any downstream fixes to the absolute bare minimum for
maintainability reasons. Any issue in the support files that doesn't cause
compilation errors or incorrect behavior (e.g. typos in comments, trailing
whitespace, wrong line endings, etc.) won't be fixed. This way, new release
can quickly be merged into the `main` branch with little to no merge conflicts.

## Updating the mirror

When TI publishes a new release:

1. Add an entry for it at the end of `releases.json`, add a section with TI's
   release notes (from `Revisions_Header.txt` in the archive) at the top of
   `upstream/CHANGELOG.md`, and commit both to `main`.
2. Run `tools/update-mirror.py`. It needs only Python 3 (standard library) and
   git. It finds the most recent tag on `mirror`, then downloads, verifies and
   commits every release listed after it in `releases.json`.
3. Review the result and push `mirror` with its tags.
4. Merge `mirror` into `main` and push `main`.

The script works on a [git worktree](https://git-scm.com/docs/git-worktree)
of the `mirror` branch. It does not create that worktree; you set it up once:

```sh
mkdir msp430-support-files
git clone -b main <repository-url> msp430-support-files/main
cd msp430-support-files/main
git worktree add ../mirror mirror
echo '{"mirror_worktree": "../mirror"}' > .setup.json
```

`.setup.json` is local to your checkout and ignored by git. Relative paths in it
are resolved relative to the directory containing it.

### `releases.json`

The list of releases, oldest first. Each entry has:

- `version`: the version of the support files
- `date`: the release date. Usually this is the date stated on TI's release
  page. Some pages state a date before the newest file in the archive, which
  cannot be right. In those cases the date of the newest file in the archive
  is used. `date_source` says which one was used.
- `release_page`: the TI page that lists the release
- `zip`: the URL of the support files archive
- `md5`: the MD5 checksum of the archive
- `strip_prefix`: the top-level directory removed from all paths in the archive

Releases that are not available as zip archive have `"manual": true` instead of
`zip` and `strip_prefix`, and `source` gives the URL of the download containing
them (`md5` is its checksum). `tools/update-mirror.py` stops at such a release;
import it by hand, then run the script again to continue after it.

### Importing version 1.200

Version 1.200 is only available as part of the offline installer of Code
Composer Studio 7.2.0, as BitRock InstallBuilder executable. The installer has
to be run to extract the files; the commands below run it in a container
without network access. When `tools/update-mirror.py` stops at version 1.200:

```sh
# in an empty scratch directory
curl -LO https://software-dl.ti.com/ccs/esd/CCSv7/CCS_7_2_0/exports/CCS7.2.0.00013_linux-x64.tar.gz
md5sum CCS7.2.0.00013_linux-x64.tar.gz  # 7c89745cd4f7067f9ba7b8851b4db0cf
component=com.ti.msp430.gcc_header_files_root.gtk.linux.x86_64_7.2.5
tar xzf CCS7.2.0.00013_linux-x64.tar.gz --strip-components=4 \
    CCS7.2.0.00013_linux-x64/baserepo/msp_linux64_repo/binary/$component
unzip $component downloads/ti_msp430pack_header_files_gcc_setup64_7.2.5.bin
chmod +x downloads/*.bin
mkdir out
podman run --rm --network=none --timeout=120 \
    --userns=keep-id --user "$(id -u):$(id -g)" \
    -v "$PWD/downloads:/in:ro" -v "$PWD/out:/out" docker.io/library/ubuntu:22.04 \
    /in/ti_msp430pack_header_files_gcc_setup64_7.2.5.bin --mode unattended --prefix /out/ccs
```

The installer does not exit after unpacking the files (the `--timeout` ends
it). Check that `out/ccs/install_logs/*.log` lists the unpacked files. Then,
with `scratch` being the scratch directory, create the commit in the mirror
worktree:

```sh
cd msp430-support-files/mirror
git rm -r -q .
cp scratch/out/ccs/ccs_base/msp430/ReleaseNotes_MSP430_GCC_Header_Files.txt .
mkdir include
cp scratch/out/ccs/ccs_base/msp430/include_gcc/* include/
git -c core.autocrlf=false add --all --force .
../main/tools/update-mirror.py --print-message 1.200 |
    GIT_AUTHOR_DATE=2017-06-10T12:00:00+0000 \
    GIT_COMMITTER_DATE=2017-06-10T12:00:00+0000 \
    git commit -q --cleanup=verbatim -F -
git tag v1.200
```

The installed `include_gcc` folder corresponds to the `include` folder of the
zip archives, and `ReleaseNotes_MSP430_GCC_Header_Files.txt` to their
`Revisions_Header.txt` file. The file contents are kept byte for byte.

## License

The support files are Copyright (c) Texas Instruments Incorporated and
licensed under the BSD-3-Clause license, as stated at the top of each file.
See [LICENSE](LICENSE) for details.

The update script `tools/update-mirror.py` is licensed under the same
BSD-3-Clause license, as stated in its SPDX header.
