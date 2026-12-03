# «Переулки» в Unreal Engine 5

Эта папка содержит игровой модуль C++, настройки, экспортёры Unity и импортёры Unreal для переноса `Street.unity`. Главная сцена игры открывается в Unreal Engine 5.8.4 как `/Game/Pereulki/Maps/Street`. В этом PR хранятся исходники переноса. Контент Unreal воспроизводится из рабочего HDRP-проекта Unity 6000.6.7f1.

## Получение карты для редактора

1. Выберите рабочую копию HDRP, из которой нужна игровая карта. Для отчётов этого переноса использовалась `Assets/Scenes/Street.unity` с SHA-256 `6a8ce3e2257d423efc1eb285e56b5cdc8040bb3f496131e6e91331af6b2c0f9d`. Данные текущей Unity-ветки могут отличаться от этой рабочей копии.
2. Если папка `Transfer` из локального результата уже доступна, скопируйте её рядом с `Pereulki.uproject`. Иначе экспортируйте карту и ресурсы из временной копии. Понадобятся Unity 6000.6.7f1, Python и FFmpeg для декодирования трёх пространственных звуков.

```powershell
.\Scripts\export\Export-UnitySnapshot.ps1 -UnityProject '<рабочая папка Unity_Walk>' -Snapshot '<новая временная папка>' -WithSourceEvidence
```

3. Установите Visual Studio Build Tools с MSVC x64, Windows SDK и .NET Framework SDK. Соберите модуль и импортируйте содержимое `Transfer`.

```powershell
.\Run-Editor.ps1 -Mode Build
.\Run-Editor.ps1 -Mode Import
.\Run-Editor.ps1 -Mode Verify
.\Run-Editor.ps1 -Mode Navigation
.\Run-Editor.ps1 -Mode Open
```

4. Нажмите **Play** в редакторе. Для запуска в режиме игры воспользуйтесь `Run-Editor.ps1 -Mode Play`.

## Проверка

- `-PereulkiVerifyRuntime` запускает проверку персонажа, задания, сохранения и света без записи игровых слотов.
- `-PereulkiVisualQA` сохраняет кадры и время кадра. При оконном тесте добавьте `-ForceRes -ResX=1920 -ResY=1080`, чтобы результат соответствовал заданному разрешению.
- При повторном импорте Unreal обновляет созданные импортёром акторы. Используйте копию проекта, если в карте уже есть ручные правки.

Папки `Content`, `Transfer`, `Saved` и `Binaries` генерируются локально. Исходный проект Unity для переноса открывается только в отдельной временной копии. Источники и лицензии ресурсов экспортируются в `Transfer/SourceEvidence`.

## Двор дома №5

Для локальной доработки дома №5 и его двора после импорта Street выполните:

```powershell
python .\Scripts\export\prepare_courtyard5_facades.py .
.\Run-Editor.ps1 -Mode Courtyard5
.\Run-Editor.ps1 -Mode VerifyCourtyard5
```

Генератор находит подоконники в исходных мешах и записывает две маски подтёков. Импорт применяет варианты материалов фасадов, остекления, покрытий и растительности, затем добавляет пять декалей. Инструмент проверяет исходные трансформации, меши и коллизии перед сохранением. Для пяти контрольных ракурсов добавьте `-PereulkiCourtyard5QA` к `-PereulkiVisualQA`.

### Зимний двор

После подготовки предыдущей версии двора соберите карты материалов из ZIP `snow_02_8k.blend.zip`, `snow_01_8k.blend.zip` и `asphalt_snow_8k.blend.zip`. Конвертер использует локальный FFmpeg, его путь можно указать параметром `--ffmpeg`.

```powershell
python .\Scripts\export\prepare_courtyard5_supplied.py "$env:USERPROFILE\Downloads" .\Transfer\Courtyard5\Winter\Supplied
python .\Scripts\unreal\courtyard5_winter_field.py .\Transfer
.\Run-Editor.ps1 -Mode Courtyard5Winter
.\Run-Editor.ps1 -Mode VerifyCourtyard5Winter
```

Фасады, осадки на земле и материалы растительности ограничены зоной двора №5. Модель облачности и настройки освещения действуют на карту Street. Сезон запускается по назначенному материалу неба, без новых настроек игрового процесса.

После зимнего импорта можно построить и проверить снежную ленту вдоль внутренних бордюров:

```powershell
.\Run-Editor.ps1 -Mode Courtyard5CurbSnow
.\Run-Editor.ps1 -Mode VerifyCourtyard5CurbSnow
```

Геометрия профиля строится по исходным треугольникам газона, бордюра и дорожки. Лента использует зимние карты `snow_02` и `snow_01` и сохраняется отдельным визуальным мешем без коллизии. Для съёмки одинаковых ракурсов добавьте `-PereulkiCourtyard5CurbSnowQA` к `-PereulkiVisualQA`.

Чтобы распространить снежные кромки на всю карту Street, подготовьте три комплекта зимних текстур и примените рассчитанные профили.

```powershell
python .\Scripts\unreal\street_snow_profile.py .\Transfer .\Transfer\StreetSnow
.\Run-Editor.ps1 -Mode StreetSnow
.\Run-Editor.ps1 -Mode VerifyStreetSnow
```

Газоны используют `snow_02`, а тротуары и дороги — `snow_01`. Снежные кромки используют ту же проекцию. Меши кромок размещаются группами и сохраняются без коллизии. Проверка после сохранения сверяет исходную геометрию, защищённые назначения материалов и проходимость Street. Уровни графики «Высокое» и «Эпическое» используют 100% разрешения игрового окна.

Зимний двор дома №5 использует пасмурное освещение, туман с постепенным усилением вдали и локальный снегопад. Снежинки анимируются материалом на видеокарте. После сборки модуля и создания зимней карты примените атмосферу и проверьте уровень.

```powershell
.\Run-Editor.ps1 -Mode Courtyard5Snowfall
.\Run-Editor.ps1 -Mode VerifyCourtyard5Snowfall
```

Основная Windows-версия игры собирается из UE5. Примените снегопад на всей карте и соберите отдельный Windows-игрок.

```powershell
.\Run-Editor.ps1 -Mode StreetSnowfall
.\Run-Editor.ps1 -Mode VerifyStreetSnowfall
.\Scripts\Package-Windows.ps1
```

Исполняемый файл появляется в `Build/Windows/Pereulki.exe`. Сохраняйте остальные папки пакета рядом с ним. Для запуска из лаунчера выберите этот файл в настройках или распакуйте Windows-архив игры в `Game` рядом с лаунчером.

### Зимнее главное меню

Главный экран собран в UMG по исходному меню Unity. Фон `Art/MenuWinter.png` снят с оригинальной камеры на зимней карте Street. В `Art/MenuFonts` находятся Caveat Bold и PT Sans с лицензиями OFL. Список сохранений открывается по центру, а настройки звука и мыши и подтверждение замены появляются слева.

«Новая игра» открывает заявление на исходной текстуре стола. При наведении на поле подписи ручка поднимается со стола. Чернила появляются при удерживании ЛКМ. Выбранный слот подтверждается кнопкой на столе. Ресурсы экрана находятся в `Content/Pereulki/Data/Menu/Employment*.png`. Команда `python .\Scripts\export\prepare_employment_desk.py <EmploymentDesk.png> .\Content\Pereulki\Data\Menu` переносит текстуру стола и заново готовит бумагу, тень и ручку.

Номера слотов выжжены на дереве. Крестик отмечает занятый слот, латунная кнопка под номером отмечает выбранный. Подписанное заявление отправляется нажатием на латунную клавишу. Команда `python .\Scripts\export\prepare_employment_slots.py .\Content\Pereulki\Data\Menu` готовит прозрачные слои гравировки, меток и клавиши по исходной текстуре стола.

Заявление лежит на 3D-модели листа A4 `SM_EmploymentPaper`. Экран подписания рисует треугольники модели с фактурой бумаги и тенью от рельефа кромки. Печатный текст набран PT Serif, подпись рисуется игроком. Исходный OBJ и фактура находятся в `Art/EmploymentPaper`. Для повторного импорта запустите `Scripts/unreal/import_employment_paper.py` из меню Python в Unreal Editor. [Авторы и лицензии листа и фактуры](Content/Pereulki/Data/Menu/EmploymentPaper-Credits.txt).

Подготовьте или обновите игровые ассеты меню перед упаковкой.

```powershell
.\Run-Editor.ps1 -Mode WinterMenu
```

Чтобы подставить новый кадр с той же камеры, передайте `-MenuPhoto <путь-к-PNG>`. Проверка `Pereulki.exe -PereulkiVisualQA -PereulkiMenuQA` сохраняет главный экран, вкладки, заявление и промежуточные кадры переходов в `Saved/VisualQA`. Для проверки замены слотов можно добавить `-PereulkiMenuQASeed` с отдельной тестовой папкой `-UserDir`. Для выпуска с проверкой перед заменой основной сборки `Scripts/Package-Windows.ps1 -Candidate` сохраняет пакет в `Build/Candidate/Windows`.

### Street без травы

В зимней карте группы травы, сухих стеблей и низкого лугового покрова скрыты в редакторе и исключены из Windows-сборки. У семи смешанных мешей отключены только травяные секции. Их гравий и опавшие листья сохраняются.

```powershell
.\Run-Editor.ps1 -Mode StreetNoGrass
.\Run-Editor.ps1 -Mode VerifyStreetNoGrass
```

После повторной съёмки зимнего двора импортируйте новый фон через `Run-Editor.ps1 -Mode WinterMenu`.

### Снег на выступах и у цоколей во дворе дома №5

На готовой зимней карте используется экспорт геометрии Street. По нему строятся отдельные снежные меши на скатах, карнизах, подоконниках, козырьках и у цоколей. Тринадцать замкнутых пристенных сугробов различаются по высоте, ширине и профилю. Их основание уходит под поверхность земли, а задний край заходит в цоколь. Материалы сугробов и снега на выступах используют карты снежного скана Snow Pile. Чистый снег на бывших газонах возле дома №5 светлее. Снежные меши не участвуют в коллизии. За частичное покрытие бордюров отвечает исходная снежная лента двора.

Запускайте этот этап после импорта сканов Snow Embankment и Snow Pile, описанного ниже.

```powershell
.\Run-Editor.ps1 -Mode House5SnowDetails
.\Run-Editor.ps1 -Mode VerifyHouse5SnowDetails
```

### Снежные валы у дорог и сугробы на бывших газонах

Snow Embankment `uhuldcyfa` расположен вдоль обеих сторон проезжей части с разрывами у перекрёстков и переходов. Snow Pile `xgxhcjxqx` размещён на бывших газонах жилых дворов. Размеры и разворот экземпляров меняются по участкам. Используются исходные меши и карты Base Color, Normal и Roughness. Материал у основания смешивает скан со снегом карты.

Для воспроизведения нужны два локальных ZIP-архива из загрузок, готовая зимняя карта и экспорт Street.

```powershell
& blender -b --factory-startup --python-exit-code 9 -P .\Scripts\export\prepare_street_snow_scans.py -- "$env:USERPROFILE\Downloads" .\Transfer\StreetSnowScans
python .\Scripts\unreal\street_snow_scans_layout.py .\Transfer
.\Run-Editor.ps1 -Mode StreetSnowScans
.\Run-Editor.ps1 -Mode VerifyStreetSnowScans
```

### Зимняя палитра фасадов дома №5

Три локальные карты Base Color получены из исходных текстур красного кирпича, светлой кладки и цоколя. Они назначаются на 14 фасадных слотов дома №5 и трёх соседних корпусов. Исходные параметры рельефа, шероховатости и масштаба текстур сохраняются. Выполняйте после настройки существующей зимней карты.

```powershell
python .\Scripts\export\prepare_house5_winter_palette.py .\Transfer
.\Run-Editor.ps1 -Mode House5WinterPalette
.\Run-Editor.ps1 -Mode VerifyHouse5WinterPalette
```

### Стыки снега во дворе дома №5

Газоны, пристенные сугробы и гряда у бордюров используют один материал снега в мировых координатах. Следы остаются на проходах и ослабевают возле стыков. Подножие сугроба на газоне врезано в исходный рельеф. Гряда перекрывает камень и уходит под край снега на дорожке. Для пристенных сугробов сохранены исходные меши и их положение.

Выполняйте после подготовки сканов, снега на земле и пристенных сугробов.

```powershell
python .\Scripts\unreal\house5_snow_join_geometry.py .\Transfer
.\Run-Editor.ps1 -Mode House5SnowJoin
.\Run-Editor.ps1 -Mode VerifyHouse5SnowJoin
```

Для видимой кромки бордюра поверх этого этапа подгоните снег по высоте камня. Снег покрывает большую часть верха. У наружной грани видна прерывистая кромка, а снег с дорожки упирается в нижнюю часть бордюра. Правка обновляет меш `SM_House5CurbRidge`.

```powershell
python .\Scripts\unreal\house5_curb_reveal_geometry.py .\Transfer
.\Run-Editor.ps1 -Mode House5CurbReveal
.\Run-Editor.ps1 -Mode VerifyHouse5CurbReveal
```

### Стыки снега на всей карте Street

Снег ложится на бордюр прерывистой грядой и уходит под снег на газоне и дорожке. Подножия исходных сканов Snow Pile и Snow Embankment повторяют рельеф, а их материал у основания совпадает с соседним покрытием. Существующие цвета и фактура покрытий `snow_01` и `snow_02` сохранены.

Выполняйте после подготовки сканов и проверки стыков во дворе дома №5. При применении обновляются снежные меши на сохранённой карте Street.

```powershell
python .\Scripts\unreal\street_snow_contacts_geometry.py .\Transfer
.\Run-Editor.ps1 -Mode StreetSnowContacts
.\Run-Editor.ps1 -Mode VerifyStreetSnowContacts
```

Проезжая часть и придорожные валы используют один набор карт цвета, нормалей и шероховатости `snow_01` с одинаковой проекцией в мировых координатах. Рисунок следов сходится у подножия вала, а на его вершине рельеф следов смягчён. На бордюрах материал переходит в `snow_02` со стороны газона. При обновлении карты проверяются материалы всех участков дороги из описи Street.
