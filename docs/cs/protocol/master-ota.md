# OTA masteru

> [← Přehled](../../../README.cs.md) · [🇬🇧 English](../../en/protocol/master-ota.md)

Panel umí aktualizovat i samotný ESP32 master. Jde o samostatný kanál oproti
[OTA modulů](ota.md): master flashuje svou vlastní aplikaci přes MQTT, zatímco
aktualizace modulů běží přes RS485 bootloader. Home Assistant nikdy nemluví
RS485. Aktualizace masteru jsou ověřené podpisem a přenos běží přes TLS.

Aktualizace masteru vyžaduje firmware masteru s `mqtt_compat` 3 (například
`1.3.0.0`) a tuto integraci s `MQTT_COMPAT` 3 (`3.0.0`). Starší mastery dál
normálně zobrazují a aktualizují moduly; karta OTA masteru se zobrazí, ale zápis
je zablokovaný.

## Požadavky

- Nastavte broker, master i MQTT integraci Home Assistantu na ověřené TLS připojení
  na portu **8883**. Master vyžaduje CA certifikát brokeru v `MQTT_CA_CERT` a
  `MQTT_HOST` odpovídající CN/SAN certifikátu. Chybějící CA způsobí, že master
  připojení odmítne; nikdy nevolá `setInsecure()` a nevrátí se tiše na
  nešifrovaný přenos.
  `SPLFLAP_MQTT_TLS=0` je viditelná explicitní výjimka jen pro izolované laboratoře.
  Tato integrace nemá vlastní přepínač TLS: publikuje přes MQTT integraci Home
  Assistantu, která musí být připojená ke stejnému TLS brokeru.
- Přečtěte párovací tajemství z **hardwarového USB sériového portu** masteru a
  uložte ho do konfigurace nebo možností integrace. Bez něj zápis do masteru
  není dostupný.

## Párování a autorizace

Při prvním spuštění master vygeneruje do NVS 32 náhodných bajtů a vypíše je jako
64 hexadecimálních znaků pouze na hardwarovém USB sériovém portu. Tajemství se
nikdy nepublikuje do MQTT, neposílá webovou konzolí, neukládá do snímků ani
záloh a nezobrazuje v panelu. Na hardwarovém USB sériovém portu odešlete `!pair`
pro rotaci; poté aktualizujte možnosti integrace.

Master ve status payloadu publikuje náhodný 32znakový hex `master_ota.challenge`
a přidaný příznak `master_ota.paired`. `paired: false` je normální stav při prvním
spuštění: první přijatý `begin` párování provede a nastaví `true`. Home Assistant
před podpisem vyžaduje striktně booleovské `paired` a platný challenge v dolním
hexadecimálním zápisu.

Příkaz `begin` kromě `version`, `size` a `sha256` nese `challenge` a `auth`.
`auth` je dolní hexadecimální zápis

```text
HMAC-SHA256(key, "sf-master-ota-v3\n" + challenge + "\n" + version +
            "\n" + size + "\n" + sha256)
```

kde `key` je 32 surových bajtů dekódovaných z 64znakového párovacího tajemství.
Home Assistant ho počítá ze stejných polí, která odešle, a z nejnovějšího
**online** challenge. Chybějící klíč, zastaralý nebo poškozený challenge,
poškozený status, špatná verze či neshoda kontrolního součtu selžou lokálně dřív,
než se cokoli publikuje. Master porovnává konstantním časem a špatný klíč nebo
znovu použitý challenge odmítne dřív, než rezervuje OTA oddíl.

## Bezpečnostní model

- Přijímají se pouze **aplikace ESP32 ve formátu `.bin`**. Master ji zapíše do
  jednoho ze dvou OTA oddílů a při neúspěšném startu se automaticky vrátí na
  předchozí.
- Home Assistant před odesláním každého bloku ověří SHA-256. Master ověří
  připravený obraz a aplikuje ho až po úspěšném ověřeném startu. Po ověřeném
  zápisu se zvýší hranice proti návratu, takže starší obraz je pak odmítnut.
- Master smí mít v jednu chvíli jen jednu firmware operaci. Běžící
  [OTA modulů](ota.md#chovani-relace) blokuje zápis do masteru a naopak.
- Úspěchem není „příkazy byly odeslány“, ale to, že se master do **pěti minut**
  znovu připojil s očekávanou verzí. Místní zápis bez očekávané verze je
  povolený, ale upozorní a potvrdí jen znovupřipojení.
- Panel před zápisem žádá potvrzení. **Zrušit** je dostupné jen během přijímání
  obrazu; po odeslání `flash` se master sám restartuje a na tomto topicu proto
  záměrně není žádná akce `reset`.
- ArduinoOTA byl z firmwaru masteru odstraněn. Neexistuje síťové obnovení; viz
  [obnovení](#obnoveni).

## Příkazy

Publikují se na `<prefix>/command/master_firmware` jako JSON (ne retained):

| Akce | Payload | Poznámky |
| --- | --- | --- |
| `begin` | `{"action": "begin", "version": "1.3.0.0", "sha256": "<64 hex>", "size": 524288, "challenge": "<32 hex>", "auth": "<64 hex>"}` | Začne přijímat obraz. V kompatibilitě 3 jsou všechna pole povinná; prázdná `version` se odmítne. |
| `chunk` | `{"action": "chunk", "data": "<base64>"}` | Připojí surové bajty obrazu. Home Assistant posílá 8190 bajtů na blok (10 920 znaků base64) s 20ms prodlevou, aby broker neztrácel QoS 0 zprávy. Každý neposlední blok má násobek tří bajtů, aby inkrementální dekodér base64 v masteru zůstal zarovnaný. |
| `flash` | `{"action": "flash"}` | Ověří a aplikuje obraz; master se automaticky restartuje. |
| `cancel` | `{"action": "cancel"}` | Zruší přijímání obrazu. Přijímá se jen během shromažďování. |

Akce `reset` neexistuje. Home Assistant přijme aplikaci do velikosti
**1,875 MiB** (1 966 080 bajtů, jeden OTA oddíl masteru) a odmítne obraz, jehož
kontrolní součet neodpovídá. Publikovaný obraz `mqtt-compat-3` má 1 477 664
bajtů, takže se bez problémů vejde.

## Stavový objekt

Master publikuje `master_ota` uvnitř `<prefix>/status`, vedle nezměněného objektu
`ota` pro moduly:

```json
{
  "version": "1.3.0.0",
  "bus_compat": 1,
  "mqtt_compat": 3,
  "ip": "10.0.1.42",
  "ota": {"state": "idle"},
  "master_ota": {
    "state": "collecting",
    "progress": 40,
    "received": 2048,
    "size": 5120,
    "version": "1.3.0.0",
    "target_version": "1.3.1.0",
    "error": null,
    "challenge": "0123456789abcdef0123456789abcdef",
    "paired": true
  }
}
```

| Pole | Typ | Význam |
| --- | --- | --- |
| `state` | string | `idle`, `collecting`, `applying`, `rebooting`, `done`, `failed` nebo `cancelled`. |
| `progress` | int | 0–100 během přijímání a zápisu. |
| `received` | int | Dosud přijaté bajty obrazu. |
| `size` | int | Očekávaná velikost obrazu v bajtech. |
| `version` | string | Verze aktuálně spuštěná na masteru. |
| `target_version` | string | Verze připraveného obrazu, pokud je známá. |
| `error` | string | Přítomné při selhání relace, včetně odmítnuté autorizace masterem. |
| `challenge` | string | Aktuální 32znakový hex autorizační challenge nebo `null`, pokud chybí či je poškozený. |
| `paired` | bool | `true` po přijatém `begin`; `false` je platné při prvním spuštění. Ne-booleovské hodnoty jsou neplatné. |

Neznámé stavy se převedou na `idle`. Offline ani retained payload nikdy
nenahradí poslední online OTA stav, takže zastaralý challenge nelze použít k
podpisu zápisu. `ip` je jen diagnostická informace; panel se na něj nepřipojuje.
Zbytek status payloadu je v [přehledu](overview.md#stavovy-payload).

## Publikované verze

Repozitář masteru publikuje na GitHub Releases `firmware.bin` a vygenerovaný
manifest `firmware.json`. Push aktualizuje průběžnou `dev` verzi, tagy tvoří
neměnné stabilní verze. Manifest masteru vypadá takto:

```json
{
  "schema": 1,
  "kind": "master-app",
  "channel": "stable",
  "version": "1.3.0.0",
  "mqtt_compat": 3,
  "bus_compat": 1,
  "image": "firmware.bin",
  "sha256": "<64 hex>",
  "notes": "paired master OTA over TLS"
}
```

`kind: "master-app"` odděluje tyto verze od seznamu modulů, který používá
`slave-app` a soubor `.hex`. `bus_compat` je zde jen diagnostický: generace
RS485 masteru se kontroluje při zápisu do modulů, ne při aktualizaci masteru.

Než Home Assistant povolí zápis do masteru, porovná `mqtt_compat` verze
**s oběma** hodnotami – s vlastním `MQTT_COMPAT` i s `mqtt_compat` připojeného
masteru (se starším aliasem `compat`). Známá neshoda zápis zablokuje, neznámá
generace masteru upozorní a ladící přepínač
`Debug: allow incompatible firmware` může známou neshodu pro vývoj snížit na
upozornění. Samotné publikování verze bránu neobchází.

## Rozhraní v panelu

Ovládání je v **Nastavení → Systém → OTA masteru**. Párovací tajemství se zadává
v konfiguraci/možnostech integrace, ne v panelu, a panel ho nikdy nezobrazí.
Text odmítnutí od masteru se převádí na stabilní klíče panelu, například
zastaralý challenge nebo selhaná autorizace. Výběr verze zobrazuje publikované
verze masteru, nejprve stabilní, pak nejnovější `dev`; HASC stáhne `.bin` až při
zápisu a ověří kontrolní součet. **Místní BIN (pokročilé)** přijímá místně
sestavenou aplikaci `firmware.bin` s očekávanou verzí. Průběh a odpočet
znovupřipojení zůstávají v této podzáložce; globální odznak není. Viz
[příručka panelu](../use/panel.md#ota-masteru).

Ve verzi 1 nejde o službu pro automatizace. WebSocket příkazy jsou
`splitflap_os/list_master_firmware_releases`,
`splitflap_os/flash_master_firmware_release`, `splitflap_os/flash_master_firmware`
a `splitflap_os/cancel_master_firmware`.

## Obnovení

ArduinoOTA ani webová konzola nejsou cesty pro aktualizaci firmwaru. Špatný obraz
se automaticky vrátí na předchozí oddíl. Pokud master po pěti minutách stále
neodpovídá na MQTT, ověřte TLS připojení, prefix, párovací tajemství a aktuální
challenge a poté master znovu nahrajte přes **USB**. Pole `ip` zůstává jen pro
diagnostiku.

## Viz také

- [OTA modulů](ota.md)
- [Příkazy](commands.md)
- [Přehled protokolu](overview.md)
- [Verze](versioning.md)
- [Panel a nastavení](../use/panel.md)
- [Řešení potíží](../automation/troubleshooting.md)
