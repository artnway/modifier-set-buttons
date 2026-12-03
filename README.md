# Modifier Set Buttons для 3ds Max

![Обложка Modifier Set Buttons](Screenshots/cover.jpg)

Настраиваемая панель кнопок модификаторов в Autodesk 3ds Max. Можно менять раскладку, подписи и иконки. **Отклик при нажатии такой же, как у штатных кнопок 3ds Max.**

[![Releases](https://img.shields.io/github/v/release/artnway/modifier-set-buttons?label=Releases&style=for-the-badge&color=1b7136)](https://github.com/artnway/modifier-set-buttons/releases)

[Установка](#установка) · [Скриншоты](#скриншоты) · [Управление](#управление) · [Сборка](#сборка-из-исходников) · [Благодарности](#благодарности) · [Telegram](https://t.me/ArtnwayClub)

## Установка

1. Скачайте [установщик v1.0.3](https://github.com/artnway/modifier-set-buttons/releases/download/v1.0.3/Modifier_Set_Buttons_1.0.3.mzp) или [ZIP с установщиком](https://github.com/artnway/modifier-set-buttons/releases/download/v1.0.3/Modifier_Set_Buttons_1.0.3.zip).
2. Если скачали ZIP, распакуйте его. Перетащите файл `.mzp` в 3ds Max и нажмите **Install** или **Update**.
3. Кнопки появятся во вкладке **Modify**. После перезапуска 3ds Max панель восстанавливается при открытии этой вкладки, если была включена.

Установщик указывает 3ds Max 2021–2027. Пакет проверялся в 3ds Max 2024, запуск редактора настроек проверен в 3ds Max 2027. Для 3ds Max 2021 требуется режим Python 3.

## Скриншоты

![Панель Modifier Set Buttons и её основные настройки](Screenshots/modifier-set-buttons.png)

[Колонки и ряды](Screenshots/layouts.png) · [Окно настроек](Screenshots/settings.png)

## Управление

- **Левый клик** добавляет модификатор к выделенному объекту через панель Modify в 3ds Max.
- Команда **Modifier Set Buttons** включает и выключает панель и запоминает выбор между сеансами. Команду можно найти через **X** или назначить горячую клавишу в категории **Artnway Scripts**.
- **Средний клик** по любой кнопке набора переключает на следующий пресет. **Правый клик** открывает список пресетов и команду **Configure Modifier Buttons**.
- **Columns** задаёт число колонок. Высота кнопок настраивается от 18 до 44 px. В **Expert Mode** число кнопок можно задать отдельно для каждого ряда.
- **Display** показывает текст, иконку или оба сразу. **Auto** подбирает иконки для выделенных кнопок по имени модификатора.

## Сборка из исходников

Выполните команду сборки из корня репозитория.

```powershell
python build_mzp.py
```

Установщик `.mzp` и ZIP с установщиком появятся в папке `dist`.

## Благодарности

В комплект входит уведомление о лицензии [Lucide Icons](LUCIDE-LICENSE.txt).
