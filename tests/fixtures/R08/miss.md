图 1 展示了年度产量。绘图脚本从源表读取数据：

```python
data = pd.read_csv("source/annual.csv", usecols=["year", "output"])
plot(data["output"])
savefig(FIG_DIR / "fig1.png")
```

图 2 的数据来源见附录表 A2。
