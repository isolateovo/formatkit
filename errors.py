class JobCancelled(RuntimeError):
    """用户主动取消。与转换失败区分开，界面显示“已取消”。"""
