# infra

Lista apek na serwerze, ich wersje i wszystko, co jest dla nich wspólne. Serwer sam pyta to repo co minutę
i wdraża różnicę, więc nie trzeba go otwierać na świat ani dawać GitHubowi klucza do niego.

```
infra/
├── .doco-cd.yml         co doco-cd ma czytać
├── apps/<nazwa>/        apki na stałe: jeden folder to jeden stack
├── tests/test-<nazwa>/  stacki tymczasowe, dodawane i usuwane przyciskami
├── RELEASES.md          dziennik wydań (powstaje przy pierwszym)
├── server/compose.yaml  doco-cd, jedyny stack dodawany ręcznie w Portainerze
├── templates/           wzór stacka i workflow dla repo apki
├── scripts/             zmiana wersji, testy, sprawdzanie
├── stacks/              dotychczasowe stacki Portainera, do przeniesienia do apps/
├── claude-ws/           stacja robocza Claude'a
└── .github/workflows/   wspólne CI i release apek oraz przyciski
```

## Jak trafia tam nowa wersja

1. Tag `v1.2.0` w repo apki nadaje obrazowi ze stage wersję `v1.2.0`.
2. Release apki uruchamia tu `set-version`, który zmienia `apps/<apka>/.env` i dopisuje wiersz do `RELEASES.md`.
3. doco-cd zauważa commit, pobiera obraz i podmienia kontener.

Push na `main` apki zmienia tylko stage, jeśli istnieje folder `apps/<apka>-stage`. Bez niego liczą się same tagi.

**Powrót do starszej wersji:** uruchom `set-version` ze starszym numerem albo cofnij commit.
**Czy się udało:** w Portainerze, w logach kontenera doco-cd. Git pokazuje tylko, co zlecono.

## Testy

- Z gałęzi: w repo apki Actions → `test` → Run workflow i wybór gałęzi.
- Z gotowego obrazu: tutaj Actions → `test-start`. Port (9000–9099) jest w podsumowaniu przebiegu.
- Koniec: `test-remove` usuwa stack razem z danymi.

Test przejmuje układ usług i sekrety z `apps/<apka>-stage`. Sekretów prod nigdy nie kopiuje.

## Nowa apka

1. Skopiuj `templates/web-app` do `apps/<nazwa-repo>`, ustaw `APP`, `VERSION` i wolny `PORT` w `.env`.
2. Skopiuj `templates/workflows/*` do `.github/workflows/` w repo apki i dodaj tam sekret `INFRA_TOKEN`.
3. Sekrety apki wpisz do `secrets.env` i zaszyfruj: `sops encrypt --age <klucz publiczny> -i secrets.env`.
   Plik musi istnieć, ale może być pusty.

Workflow `check` pilnuje portów, dokładnych wersji i tego, żeby kontener nie dostał dostępu do serwera.

## Pierwsze uruchomienie

1. Utwórz dwa tokeny: fine-grained tylko dla repo `infra` z `Contents: Read-only` oraz classic tylko z `read:packages`.
2. W Portainerze: Stacks → Add stack → Repository, adres tego repo, Compose path `server/compose.yaml`,
   zmienne `GIT_TOKEN` i `GHCR_TOKEN`.
3. Po około minucie przykładowa apka odpowiada na `http://<nazwa serwera w Tailscale>:8090`.
4. Klucz do sekretów, gdy będzie potrzebny. Na serwerze:
   `docker run --rm alpine sh -c 'apk add -q age && age-keygen'`. Prywatny wpisz jako `SOPS_AGE_KEY` w stacku
   i zapisz jego kopię poza serwerem, bo bez niego sekretów nie da się odczytać. Publiczny służy do szyfrowania.
5. `INFRA_TOKEN` dla repo apek: fine-grained, tylko repo `infra`, tylko `Actions: Read and write`.

Apkę, która działa już jako stack w Portainerze, najpierw usuń tam (bez wolumenów), a potem dodaj do `apps/`.

## Kto może wpłynąć na serwer

doco-cd steruje Dockerem, więc **kto może pushować do `infra`, ten steruje serwerem**. `check` tylko ostrzega:
serwer nie czeka na jego wynik. Dlatego:

- włącz passkey lub 2FA na GitHubie, nie dodawaj współpracowników, usuń nieużywane tokeny i aplikacje;
- nie loguj `gh` w `claude-ws` tokenem, który może pisać do `infra`;
- `INFRA_TOKEN` pozwala tylko uruchamiać workflow z tego repo, a one przyjmują wyłącznie obrazy Twoich apek;
- kto może pushować do repo apki, ten zmienia kod w jej kontenerze. Kontener nie ma dostępu do Dockera ani plików
  serwera, ale widzi sieć, w której stoi serwer.

## Zmiana repo na prywatne

Dopiero gdy serwer działa z tokenami z pierwszego uruchomienia:

1. Settings → General → Change visibility → Private.
2. Od razu potem Settings → Actions → General → Access → „Accessible from repositories owned by the user”.
   Bez tego CI apek nie znajdzie wspólnych workflow. Mogą ich wtedy używać tylko prywatne repo.
