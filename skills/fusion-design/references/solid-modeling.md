# 实体特征

从主要截面开始，先建立决定功能的实体和基准，再做切除、孔和阵列，最后处理装饰性圆角。多个闭环先读取 sketch.describe 的 profile 面积和索引。不要假定第一个轮廓是目标。
特征默认 new，切除用 operation_type=cut。多个可切实体时显式指定 participants。旋转选择不穿过实体截面的轴线。面、边拓扑变化后重新查询选择器，确认 expected_count。
