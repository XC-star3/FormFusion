# 恢复流程

无连接时检查 Fusion 是否启动、官方端口和插件运行状态。文档切换时重新读取 status 与 inspect。operation unknown 或超时后先读 task、history 和几何状态，不直接重发写操作。batch.partial 可能已有部分特征，按 done 和 step 逐项检查。
发现引用失效时按组件路径、命名特征和几何条件重选。选择数量不符时停止，复核候选。撤销前确认时间线末端操作属于当前任务，避免撤销其他人的工作。
