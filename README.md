# dayone-extract

从本地 DayOne 日记应用中直接提取条目，按年份分目录导出为 Markdown 文件，并附带媒体文件。

## 功能

- 直接读取 DayOne v2 本地 SQLite 数据库，无需导出
- 按日期命名 Markdown 文件，同一天多条自动加序号
- 按年份分目录存放
- YAML frontmatter 包含日期、日记本、标签、设备等元数据
- 媒体文件（照片/视频）复制到对应年份的 `media/` 子目录，相对路径引用
- 缺失的原图自动用缩略图替代
- 支持按日期范围、按日记本筛选

## 用法

```bash
# 列出所有日记本
python3 dayone_extract.py --list-journals

# 预览计划（不写文件）
python3 dayone_extract.py --dry-run

# 导出全部日记本
python3 dayone_extract.py -o ~/Desktop/diary

# 按日期范围导出
python3 dayone_extract.py --from 2024-01-01 --to 2024-12-31

# 按日记本导出
python3 dayone_extract.py -j "Journal" -o ~/Desktop/diary
```

## 输出结构

```
dayone_output/
├── 2024/
│   ├── 2024-01-01.md
│   ├── 2024-01-01-2.md          ← 同一天第二条
│   ├── 2024-01-02.md
│   └── media/
│       ├── abc123.jpeg
│       └── def456_thumb.jpeg     ← _thumb 后缀表示缩略图
├── 2025/
│   └── ...
└── 2026/
    └── ...
```

## 依赖

无外部依赖，仅需 Python 3.8+ 标准库。

## 数据来源

读取 DayOne v2 的本机数据目录：
```
~/Library/Group Containers/5U8NS4GX82.dayoneapp2/Data/Documents/
```

- `DayOne.sqlite` — 日记数据
- `DayOnePhotos/` — 原图 + Thumbnails 缩略图
- `DayOneVideos/` — 视频文件
