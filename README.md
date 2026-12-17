# emoemo

日本語のチャット文に合う絵文字を推薦する試作です。
絵文字ごとに「その絵文字を付けたくなる文」を辞書に書いておき、入力した文と意味が近いものを
埋め込みベクトルのコサイン類似度で選びます。合うものがなければ何も出しません。

推薦の計算はすべて手元の PC で行います（埋め込みモデル `intfloat/multilingual-e5-small` をローカルで実行）。
入力した文章が外部に送られることはありません。モデルは初回だけ Hugging Face からダウンロードされます（約470MB）。

## 構成

| ファイル | 役割 |
| --- | --- |
| `emoemo/data/emoji_ja.tsv` | 絵文字辞書（133個、1つに説明文3〜4個） |
| `emoemo/suggester.py` | 推薦処理。`suggest(text)` と `EmojiSuggester` |
| `emoemo/text.py` | 最後の1文の切り出し、推薦を出すタイミングの判定 |
| `emoemo/win/uia.py` | UI Automation で入力欄の文字とカーソル位置を読む（Windows） |
| `emoemo/win/app.py` | 常駐アプリ。カーソル近くに候補を出し、Tab/1〜3で挿入 |
| `tools/uia_probe.py` | Teams の入力欄が読めるかを確かめるツール |
| `tools/evaluate.py` | しきい値を決めるための評価ツール |

## Windows での動かし方

Python 3.10 以上（[python.org](https://www.python.org/downloads/windows/) のインストーラーで可）を入れたうえで、
PowerShell で次を実行します。

```powershell
git clone https://github.com/re5kn/emoemo
cd emoemo
py -m venv .venv
.venv\Scripts\activate
pip install -e ".[win,dev]"
```

### 手順1: Teams の入力欄が読めるか確かめる（数分）

```powershell
python tools/uia_probe.py --marker
```

起動したら Teams のチャット入力欄をクリックして文字を打ちます。表示を見て次を確認してください。

- 「カーソルより前の文字」に打った文字が出るか
- 「カーソル位置」に座標が出て、赤い印がカーソルの位置に重なるか

Ctrl+C で終了すると、アプリごとに ○/× のまとめが出ます。比較のためメモ帳でも試すと分かりやすいです。
結果を共有するときは `--no-text --log probe.txt` を付けると、入力した文字を伏せたログが残ります。

### 手順2: 推薦だけを試す

```powershell
python -m emoemo "リリースおめでとうございます！"
python -m emoemo -v            # 対話モード。上位5件のスコアも表示
```

Python から使う場合:

```python
from emoemo import suggest
suggest("資料ありがとうございます、助かりました。")   # 例: ['🙏', '🙌']
```

### 手順3: 常駐アプリを試す

```powershell
python -m emoemo.win.app --debug                       # すべてのアプリで動く
python -m emoemo.win.app --apps ms-teams.exe,notepad.exe   # 指定したアプリだけ
```

文を書いて「。」「！」を打つか、1秒手を止めると、カーソルの下に候補が出ます。

- **Tab**: 1番目の絵文字を挿入
- **1〜3**: その番号の絵文字を挿入
- **Esc**: 閉じる（ほかのキーを押すか5秒たっても閉じます）

同じ文に対しては一度しか候補を出しません。パスワード欄は読みません。終了はコンソールで Ctrl+C です。
新しい Teams の実行ファイル名は `ms-teams.exe` です（手順1のツールの表示でも確認できます）。

## 精度の調整

調整するのは「しきい値」と「辞書の説明文」の2つです。

1. `tools/samples.tsv` を実際のチャット文20〜30件に書き換える（2列目は付いてほしい絵文字）
2. `python tools/evaluate.py --sweep` で、しきい値ごとの成績とおすすめ値を見る
3. 外れた文を見て、`emoji_ja.tsv` の説明文を足したり直したりする
4. 絵文字が付かなくてよい文に付いてしまったら、その文を `emoji_ja.tsv` の「絵文字なし」（絵文字が `-` の行）に足す

`python -m emoemo -v` では、上位の候補と一緒に「絵文字なし」の例文との類似度も表示されます。

`multilingual-e5` は無関係な文どうしでも 0.7〜0.8 程度の類似度が出るため、しきい値は 0.85 前後になります。
初期値の 0.86 はまだ実データで調整していない仮の値です。

## 試作の制限

- 候補の表示は Tk の標準ウィンドウなので、絵文字が白黒で表示されることがあります
- IME で変換中の文字が確定前に読まれるアプリでは、変換中に候補が出ることがあります
- 候補を表示している間は Tab と 1〜3 のキーを横取りします（ほかのキーを押すと閉じて元に戻ります）
- アプリが UI Automation に対応していないと動きません（手順1で確認できます）

## テスト

```bash
pytest
```

テストは本物のモデルの代わりに簡易的なベクトルを使うので、モデルのダウンロードなしで動きます。
