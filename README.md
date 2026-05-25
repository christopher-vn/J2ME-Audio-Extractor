# J2ME Audio Extractor

Universal audio extractor for J2ME mobile games (.jar/.zip).  
Automatically detects the engine format and extracts all audio tracks — no configuration needed.

---

## Supported engines

| Engine | Detection method | Example games |
|---|---|---|
| Gameloft IGP | MIME table in file `0` | Iron Man 2, Gangstar series, Zombie Infection |
| Gameloft LZMA | `ResInfo.bin` in JAR | Motocross Trial Extreme |
| Overtaker | `ca.java` packed format | The Overtaker 3D |
| Blind scan | Magic bytes (MThd, RIFF, AMR) | Silent Hill: Orphan, Ridge Racer Drift |

## Supported audio formats

MIDI · MP3 · WAV · AMR-NB

## Usage

```bash
# Extract audio from a JAR or ZIP
python j2me_audio_extractor.py scan game.jar ./output/

# Scan an unpacked directory
python j2me_audio_extractor.py scan unpacked/ ./output/

# Enable MP3 search (disabled by default — prone to false positives)
python j2me_audio_extractor.py scan game.jar ./output/ --mp3

# Set minimum MP3 block size
python j2me_audio_extractor.py scan game.jar ./output/ --mp3 --min-mp3 8192

# Generate a rename map from extracted files
python j2me_audio_extractor.py genmap ./output/ names.txt

# Apply a rename map
python j2me_audio_extractor.py scan game.jar ./output/ --map names.txt

# Show archive info without extracting
python j2me_audio_extractor.py info game.jar
```

## Options

| Option | Description |
|---|---|
| `--mp3` | Enable MP3 search in blind scan |
| `--min-mp3 <bytes>` | Minimum MP3 block size (default: 4096) |
| `--skip-ext <ext>` | Skip files with given extension (repeatable) |
| `--map <file>` | Rename map file for output |

## Requirements

Python 3.8+  
No third-party dependencies — uses only the standard library (`lzma`, `zipfile`, `struct`).

## Tested games

See [tested_games.txt](tested_games.txt) for the full list.  
25+ games from: Gameloft, EA Mobile, Konami, Namco and others.

## License

MIT © Christopher_VN, 2026

---

# J2ME Audio Extractor

Универсальный распаковщик аудио из J2ME мобильных игр (.jar/.zip).  
Автоматически определяет формат движка и извлекает все аудиодорожки — без ручной настройки.

---

## Поддерживаемые движки

| Движок | Определение | Примеры игр |
|---|---|---|
| Gameloft IGP | MIME-таблица в файле `0` | Iron Man 2, серия Gangstar, Zombie Infection |
| Gameloft LZMA | `ResInfo.bin` в JAR | Motocross Trial Extreme |
| Overtaker | packed-формат `ca.java` | The Overtaker 3D |
| Blind scan | Magic bytes (MThd, RIFF, AMR) | Silent Hill: Orphan, Ridge Racer Drift |

## Поддерживаемые форматы аудио

MIDI · MP3 · WAV · AMR-NB

## Использование

```bash
# Извлечь аудио из JAR или ZIP
python j2me_audio_extractor.py scan game.jar ./output/

# Сканировать распакованную директорию
python j2me_audio_extractor.py scan unpacked/ ./output/

# Включить поиск MP3 (выключен по умолчанию — много ложных срабатываний)
python j2me_audio_extractor.py scan game.jar ./output/ --mp3

# Задать минимальный размер MP3 блока
python j2me_audio_extractor.py scan game.jar ./output/ --mp3 --min-mp3 8192

# Создать шаблон файла переименования
python j2me_audio_extractor.py genmap ./output/ names.txt

# Применить файл переименования
python j2me_audio_extractor.py scan game.jar ./output/ --map names.txt

# Показать информацию об архиве без извлечения
python j2me_audio_extractor.py info game.jar
```

## Опции

| Опция | Описание |
|---|---|
| `--mp3` | Включить поиск MP3 в blind scan |
| `--min-mp3 <байт>` | Минимальный размер MP3 блока (по умолчанию: 4096) |
| `--skip-ext <расш>` | Пропускать файлы с данным расширением (можно повторять) |
| `--map <файл>` | Файл маппинга для переименования результатов |

## Требования

Python 3.8+  
Сторонние зависимости отсутствуют — используется только стандартная библиотека (`lzma`, `zipfile`, `struct`).

## Протестированные игры

Полный список — в файле [tested_games.txt](tested_games.txt).  
25+ игр от: Gameloft, EA Mobile, Konami, Namco и других.

## Лицензия

MIT © Christopher_VN, 2026
