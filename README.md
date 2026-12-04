# klipper-vibr-report-libreq1pro

[English](README.en.md) · Русский

Интерактивные отчёты по скоростным вибрациям для LibreQ1Pro.

![Реальный замер Q1 Pro](docs/images/vibr-test-report.png)

## Установка из GitHub

```bash
git clone https://github.com/GNUGiminot/klipper-vibr-report-libreq1pro.git
cd klipper-vibr-report-libreq1pro
bash install.sh
```

Добавлять include следует выше блока SAVE_CONFIG в простое принтера. После изменения Python-кода перезапустить процесс Klipper.

# klipper-vibr-report for LibreQ1Pro

Speed-dependent vibration measurements and offline HTML/CSV reports for QIDI Q1 Pro running LibreQ1Pro and modern Klipper. Separate adaptation of [klipper-vibr-report](https://github.com/GNUGiminot/klipper-vibr-report); original GPL-3.0 licensing and ShakeTune motion-pattern attribution are retained.

## Установка на LibreQ1Pro

Целевая среда: Linux aarch64, CPython 3.13, Klipper с рабочим акселерометром. Офлайн-комплект содержит NumPy 2.2.2; он устанавливается только в `.venv` этого проекта. NumPy Klipper, системные пакеты и службы установщик не меняет. Компонент `gcode_shell_command` не нужен.

```bash
git clone https://github.com/GNUGiminot/klipper-vibr-report-libreq1pro.git
cd ~/klipper-vibr-report-libreq1pro
bash install.sh
```

При установке без сети перенесите всю папку проекта, включая `offline/`, и выполните `bash install.sh`. Встроенные компоненты ОС: bash, CPython 3.13 с venv/ensurepip. Сам Python ОС не распространяется в этом дополнении; он входит в образ LibreQ1Pro. Версии и SHA256 пакетов указаны в offline/.

Во время печати можно подготовить только среду: `VIBR_PREPARE_ONLY=1 bash install.sh`. Модули при этом не подключаются.

Установщик создаёт отдельную среду и две ссылки интеграции, но не редактирует printer.cfg, не перезапускает Klipper и не запускает движение. В printer.cfg добавьте одну строку **после окончания печати**, затем выполните RESTART:

```ini
[include vibr_test.cfg]
```

## Использование

При пустом столе и отсутствии печати:

```gcode
VIBR_TEST
```

Макрос выполняет хоминг и движения. Физические испытания адаптации пользователь выполняет самостоятельно. Параметры:

```gcode
VIBR_TEST PASSES=1 MIN_SPEED=30 MAX_SPEED=300 SPEED_INCREMENT=5 ACCEL=5000 SIZE=80 Z_HEIGHT=20 TRAVEL_SPEED=300 CLEAN=0 QUIET=35 PEAK=60 ALLOW_UP=0
```

CHIP — необязательное имя акселерометра при нескольких датчиках. Печать/пауза и неверные диапазоны блокируются до хоминга. Настройки input shaper не меняются, SAVE_CONFIG не вызывается. Временно изменённые лимиты скорости возвращаются после нормального окончания; после аварии/прерванного теста проверьте лимиты или выполните RESTART в безопасном состоянии.

Каждый запуск получает уникальное имя CSV. Новый отчёт использует только его измерения, без подстановки старого удачного архива. Построение асинхронно: сообщение об окончании движения не означает готовность HTML.

```gcode
VIBR_REPORT_STATUS
VIBR_COMPARE RUNS=3
VIBR_REPORT_STOP
```

STOP останавливает только расчёт отчёта, а не физический тест. Для экстренной остановки движения используйте штатную аварийную кнопку. `stop.sh` вызывает тот же ограниченный остановщик. `start.sh` / `vibr_report.sh --input <CSV-or-archive> --out <folder>` позволяют строить отчёты вручную без движения.

Результаты: `~/printer_data/config/vibr_report_results/`, доступны через Mainsail. `last_report.log` содержит ошибки анализа. Архив исходных CSV проверяется перед удалением временных оригиналов. Сравнение и рекомендации Orca сохранены из исходного проекта. Нормализованные уровни условны: это не непосредственная проверка натяжения ремней или крепости конструкции.

## Проверки и ограничения

Автоматические проверки используют синтетические ускорения: валидацию макросов, запрет запуска при печати, современные лимиты minimum_cruise_ratio, уникальные серии, целостность архива, HTML и расчёты. Они не подтверждают физическую механику принтера. ShakeTune не требуется; названия команд различаются и позволяют совместную установку.

## Удаление

Уберите include из printer.cfg, выполните RESTART после окончания печати, затем `bash uninstall.sh`. Удаляются только собственные ссылки интеграции. Результаты, проект и среда сохраняются.

## Отчёт по современному ShakeTune

`bash start.sh --stdata tests-45.stdata tests-135.stdata --output report.html` читает записи команды CREATE_VIBRATIONS_PROFILE и строит таблицы по углам, дробным скоростям, энергии и частотам пиков. Повторы сводятся медианой энергии. Записи AXES_SHAPER_CALIBRATION и старые квадратные VIBR_TEST используют другие методики. Пакеты NumPy и Zstandard входят в офлайн-комплект ARM64.

Импорт STDATA использует тот же интерактивный шаблон, что и VIBR_TEST. Направление выбирается над графиком. Параметры Orca можно задать вручную или передать файл через `--gcode path/to/job.gcode`. Уровни нормируются внутри каждого направления, а скорость и число повторов доступны в исходных данных.

## Текущие замеры и настройки Orca

VIBR_TEST использует измерения текущего запуска. Скорости, слой, ширина линии и объёмный расход читаются из последнего G-code. Импорт ShakeTune теперь тоже выбирает последний G-code автоматически. Для явного выбора служит --gcode. Имя файла отображается в HTML. Несохранённые в G-code изменения открытого профиля Orca недоступны анализатору.

[Протокол чистой установки из GitHub](docs/installation-validation.md).
