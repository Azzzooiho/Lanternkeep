# The signing key

Every release is signed. Lanternkeep refuses a release that isn't signed with your key, so nobody can slip in a fake
update. The key has two halves:

- **The secret half** makes signatures. Only you and the locked storage of GitHub have it. Never paste it into a chat, a
  screenshot or a file in this project.
- **The public half** checks signatures. It is built into the installer, and everyone may see it.

This key is only for Lanternkeep, not the one of Hearthkeep.

## Make the key (once)

On your Debian machine:

1. Install the tool:

```bash
sudo apt install -y minisign
```

2. Make the key:

```bash
cd ~ && minisign -G -W -p lanternkeep.pub -s lanternkeep.key
```

3. Show the secret half:

```bash
cat ~/lanternkeep.key
```

4. On GitHub, open the project, then **Settings → Secrets and variables → Actions → New repository secret**.
   Name: `MINISIGN_SECRET_KEY`. Secret: both lines you just saw. Press **Add secret**.
5. Put the same two lines in your password manager as a spare. If you lose them, everyone has to run the install command
   again.
6. Show the public half. The line that starts with `RW` goes into `SIGNING_KEYS` in `packaging/install.sh`. This half
   may be shared:

```bash
cat ~/lanternkeep.pub
```

7. When the spare is safe, delete the secret half from the server:

```bash
shred -u ~/lanternkeep.key
```

Turn on two-step login for your GitHub account too: whoever controls that account can publish a signed release.

## Publish a release

1. On GitHub, open **Actions → Release → Run workflow**.
2. Choose `main`, type the version, and press **Run workflow**.
3. Wait until every step is green. The last one installs the published version on clean Debian machines.

## Replace the key

1. Make a new key. Add its public half to `SIGNING_KEYS`, **after** the old one, with a space between them. Publish a
   release. It is still signed with the old key, and teaches every install the new one.
2. Put the new secret half in `MINISIGN_SECRET_KEY`, and remove the old public half. The next release uses the new key.
