# Приёмочные проверки

Запускайте команды **из корня Lead Review Studio**. Каждый приёмочный тест открывает собственный временный каталог, использует вымышленные компании и не затрагивает ваш `workspace.json`.

## Весь набор одним запуском

```sh
PYTHONDONTWRITEBYTECODE=1 LRS_REQUIRE_BROWSER=1 python3 -m unittest discover -s tests -p 'test_*.py' -v
```

Укажите `LRS_CHROMIUM` в окружении, если Chromium установлен не в стандартном месте. Без `LRS_SCREENSHOTS` команда не пишет скриншоты или совместные логи, поэтому её можно повторить в чистой копии. Для снимков используйте отдельную папку на каждый запуск.

## Сервер и данные

```sh
python3 -m unittest discover -s tests -p test_http.py -v
python3 -m unittest discover -s tests -p test_batch_http.py -v
python3 -m unittest discover -s tests -p test_screening_http.py -v
python3 -m unittest discover -s tests -p test_backup_http.py -v
python3 -m unittest discover -s tests -p test_profiles_http.py -v
python3 -m unittest discover -s tests -p test_identity_http.py -v
python3 -m unittest discover -s tests -p test_selected_export_http.py -v
```

Тесты запускают именно `server.py` через CLI, узнают реально назначенный локальный порт, выполняют HTTP-запросы к 127.0.0.1 и корректно останавливают процесс. Отдельно проверяются предел базы, импорт с ошибкой, сохранение после повторного запуска процесса, конфликт версий, обратный импорт и политика загрузки ресурсов. Зависимостей, кроме стандартной библиотеки Python, нет.

## Браузер

```sh
LRS_REQUIRE_BROWSER=1 python3 -m unittest discover -s tests -p test_browser.py -v
LRS_REQUIRE_BROWSER=1 python3 -m unittest discover -s tests -p test_batch_browser.py -v
LRS_REQUIRE_BROWSER=1 python3 -m unittest discover -s tests -p test_screening_browser.py -v
LRS_REQUIRE_BROWSER=1 python3 -m unittest discover -s tests -p test_backup_browser.py -v
LRS_REQUIRE_BROWSER=1 python3 -m unittest discover -s tests -p test_profiles_browser.py -v
LRS_REQUIRE_BROWSER=1 python3 -m unittest discover -s tests -p test_identity_browser.py -v
LRS_REQUIRE_BROWSER=1 python3 -m unittest discover -s tests -p test_selected_export_browser.py -v
```

Только для этой проверки в среде разработки нужен установленный Python Playwright и работающий Chromium. Если браузер не из PATH, задайте `LRS_CHROMIUM=/полный/путь/к/chromium`. С `LRS_REQUIRE_BROWSER=1` отсутствие браузера считается ошибкой, а не пропуском. Для снимков вымышленных данных задайте `LRS_SCREENSHOTS=./evidence/browser`.

Браузерные проверки проходят реальный интерфейс на 360 и 1440 CSS-пикселях, а не имитацию DOM. Внешние запросы прерываются, а их появление считается провалом теста. Проверка не обращается к сайтам компаний и не использует клиентские CSV.
