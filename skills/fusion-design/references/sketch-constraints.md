# 草图约束

创建草图后用 sketch.describe 记录原点引用。矩形检查四条边是否已有水平和竖直约束，再约束原点和对角点两向尺寸。若建点时 Fusion 自动推断对齐关系，可将新点先放到偏离轴线的位置，再标注 x 和 y，避免重复约束。
dimensions.distance 接收两个草图点，orientation 选 x、y 或 aligned，text 是尺寸文字的草图坐标。圆心用 centerSketchPoint，直径用圆曲线 token。参考尺寸设置 driving=false 且不传 value。失败时核查自由度与冗余约束。
