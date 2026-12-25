"""Hover help for Archive's Tk controls. No I/O or network queries in help handlers."""
import os
import sys
import tkinter as tk

ROUTE='逐个文件优先匹配魔搭直连，确认缺失才用 HF 补齐。魔搭中断先重试，改用 HF 前会询问。HF 可能消耗代理流量。'
RESERVE='默认预留 10 GB。预计剩余空间低于此值时暂停下载。只影响本次运行，不会预先占用空间。'
CHECK='按本地清单读取文件并核对完整性。无需联网，大模型可能耗时较长。'
DOWNLOAD='下载结束自动校验。魔搭优先，缺项可能使用 HF 流量。'
OFFLINE='核对离线运行需要的工具和依赖。数字是本盘去重后的缺项数，共用组件只计一次。先预览，确认后才归档。'
TRACK='查看重点社区模型的权重、分片和魔搭匹配情况。数字表示未读提醒，确认后才下载。'
REVIEW='查看查新报告、检查新版本或设置本机每周检查。日期表示最近一份报告的月/日。打开窗口不会下载模型。'
HINTS={
 '同步清单':'从已绑定的 GitHub 仓库获取模型与通用建议，不下载权重。失败时沿用本机清单。',
 '查看推荐':'查看推荐理由、固定版本和预计容量，确认后另存。',
 '确认另存':'加入现有下载队列，保留旧模型和断点。',
 '原项目详情':'查看原来的下载范围和本地记录。',
 '问本机 Codex':'打开维护助手并预填问题。确认发送后才调用本机 Codex。',
 '启动时同步公共清单（每天最多一次）':'每天首次打开时尝试同步清单，不下载模型。',
'软件更新':'查看 AI Archive 的新正式版。只更新程序，不下载模型，不自动安装。',
'检查软件更新':'查询当前 GitHub 仓库的最新正式版，按数字比较版本号，不下载程序。',
'设置发布仓库':'仅适用于未绑定的程序包，请填写信任的公开仓库。正式发布包由构建流程固定来源。',
'GitHub 发布页':'在浏览器中查看绑定仓库的正式版、历史版本和发布说明。',
'每天自动检查正式版，仅提醒，不自动下载':'程序开着时每 24 小时检查一次 GitHub 正式版，不创建计划任务。发现更新时在设置处提示。',
'下载更新包':'确认后将对应版本的 ZIP 保存到自选目录，校验 SHA-256，不会自动解压或替换当前程序。',
'停止下载更新':'停止本次软件包下载，清除本次创建的临时文件，模型任务继续运行。',
'保存并退出':'先暂停当前任务，等待读写结束后保存进度和队列，再退出。',
'启动时自动继续上次运行中的任务':'默认关闭。开启后，同一收藏盘、同一启动方式下会尝试继续上次正常退出时正在运行的任务。手动暂停的队列仍需点击继续。',
'设置':'调整磁盘预留和启动续传，查看维护和已取消任务。数字表示未读的权重跟踪提醒。',
'隐藏':'从主列表和我的收藏中隐藏当前项目，不删除文件。可在设置中恢复显示。',
'已隐藏':'回到主列表，只显示本盘已隐藏的项目，点恢复显示即可找回。',
'我的收藏':'只列出本盘已下载齐全且未隐藏的项目，含待校验项。双击可打开模型目录。续传请回主列表。',
'选择保存位置':'选择收藏盘或已有的 AI-Archive 文件夹。切换后重新读取本地记录，不会搬走原文件。',
'打开目录':'在资源管理器中打开当前收藏根目录。',
'打开模型目录':'打开所选模型的文件夹，不启动模型。',
'详情':'查看收藏理由、所需文件、来源与本地记录。',
'查看问题':'查看异常记录和文件明细，再决定如何处理。',
'查看跟踪':'查看首发权重是否齐全。仅有说明文件时请等待，不会启动下载。',
'下载整仓':'按清单保存整个仓库。'+DOWNLOAD,
'下载两仓':'保存本项需要的两个仓库。'+DOWNLOAD,
'下载文件':'只保存本项指定的文件。'+DOWNLOAD,
'下载主模型':'仅下载指定的主模型和配套文件，跳过其他规格。'+DOWNLOAD,
'下载便携包':'按所选显卡下载一个 Windows 便携包，来源为 GitHub。不会自动安装。',
'补充下载':'扩充已选的 InfiniteTalk 方案。先核对已有文件，再下载缺项。'+DOWNLOAD,
'继续下载':'按原任务检查文件和断点，尽量从上次中断处继续。'+DOWNLOAD,
'查看队列':'查看全部排队顺序、正在处理的项目，或移出等待项。',
'加入所选':'将勾选的安装包按顺序加入队列，每包占一个位置。',
'加入队列':'排在现有任务后面。最多 10 项，逐项下载并校验。队列暂停时需点“继续队列”。',
'队列已满':'队列包含正在处理的任务，最多容纳 10 项。',
'排队校验':'加入队列等待本地校验。不会重新下载模型。',
'进行中':'本项正在处理，进度见页面底部。需要中断时请用“暂停队列”。',
'自检中':'下载后正在从磁盘重新读取并校验文件。通过后再开始下一项。',
'移出':'从队列移出这一项，保留已有文件、断点和记录。',
'继续队列':'从队首继续，校验通过后再处理下一项。仍然优先魔搭。',
'暂停队列':'暂停当前任务和后续排队项，保留进度。正常退出后保留队列。',
'取消下载':'先停止当前下载，再选择保留断点、清除断点或预览本任务的文件。不会直接删除。',
'取消':'放弃本次操作并返回。',
'关闭':'关闭这个窗口，返回上一层。',
'完成':'关闭设置，已调整的选项在本次运行中生效。',
'核对并补齐':'确认后联网获取清单，核对已有文件并下载缺失内容，可能使用 HF 流量。',
'原始仓库':'在浏览器打开原发布页，便于核对作者、版本和许可。',
'魔搭候选':'在浏览器打开候选仓库。是否同版还要核对文件和哈希。',
'重试魔搭':'保留进度，再次尝试从魔搭下载当前文件。',
'仅此文件用 HF':'允许当前文件使用 HF，可能消耗代理流量或需要重下整个文件。下一个文件仍优先魔搭。',
'仅暂停':'保留本次任务、已下载文件和断点，回主列表后可继续。',
'取消并暂存断点':'取消任务并保留已写入文件和断点。以后可从设置中的“已取消”恢复。',
'取消并清除断点':'清除本任务独占的下载断点，保留已落盘文件和共用断点。清掉的部分需要重下。',
'预览并清理本模型':'先校验并列出本任务可删除的文件和断点。预览阶段不会删除文件。',
'返回并暂停':'停止预览并保留暂停状态，不执行清理。',
'取消并永久清理':'确认后永久删除预览列出的本任务独占内容。请核对选中项目和路径，删除后无法从程序恢复。',
'旧版文件默认保留':'旧记录无法证明下载前是否已有文件。只有确认它们属于本次任务时才勾选，否则保留。',
'恢复选中任务':'恢复选中任务的下载计划。回主列表继续，已清除的内容需要重下。',
'选择安装包':'可多选便携包加入队列，下载中也可以继续追加。',
'补齐全部':'按顺序补齐未收录的便携包，逐包进行 SHA-256 校验。',
'核对收录':'核对本地压缩包的 SHA-256，匹配后收录。',
'检测来源':'可选。联网预查魔搭与原仓库的文件清单，不下载权重。平时直接点击下载即可自动选源。',
'停止检测':'停止来源预查，不会中止模型下载。',
'停止检测中':'已请求停止，等待当前查询结束。',
'自动查新':REVIEW,'权重跟踪':TRACK,'离线保障中心':OFFLINE,
'维护助手':'检查本盘容量、断点、校验和备份待办。可预览问题并确认是否交给本机 Codex 分析。',
'刷新本地记录':'手动复制或移动文件后，重新读取本盘库存和离线缺项。不会下载或执行全盘哈希校验。',
'已取消':'查看取消过的任务，可恢复下载计划。已删除的文件和断点不能直接恢复。',
'校验':CHECK,'校验选中':CHECK,
'刷新':'重读本地记录并更新列表，适合手动复制文件后使用。',
'工具':'导出库存、查重复、制作和核对迁盘清单。',
'查看明细':'查看选中项目的记录、文件路径和异常信息。',
'检查更新':'查询上游仓库的权重、配置和版本。只读公开元数据，可能使用代理流量。下载需另行确认。',
'取消任务':'请求停止当前操作，等待正在处理的步骤结束。不会删除已收藏的模型。',
'编辑资料':'修改本盘收藏策略、试用状态和备注。',
'保存资料':'保存选中项目的策略、试用状态和备注，不修改模型文件。',
'下载新版':'核实更新范围并确认容量后另存，原收藏保留。',
'隐藏选中':'从当前盘列表隐藏这个项目，保留文件和巡检。可在“已隐藏”筛选中恢复。',
'恢复显示':'将此项重新显示在本盘列表，无需重新下载。',
'整理目录':'将选中的另存版本移动到规范目录并更新路径记录。请先关闭使用这些文件的程序。',
'撤销整理':'将该项目移回整理前的目录并更新记录。不会撤销下载。',
'另存新版':'确认空间和版本后，另建目录下载新版本。原版保留，会增加磁盘占用。',
'全部校验':'对有完成记录的项目逐项进行本地校验，可能长时间读取硬盘。',
'全部检查更新':'检查主列表可比对的仓库，含未下载和已收藏项，不受筛选影响。跳过隐藏、排队、未完成和固定文件项。仅查元数据。',
'发现新模型':'查找近 30 天发布的清单外模型，结果进入查新报告。只查元数据，不下载模型。',
'定位版本':'在主列表查看已有的同一版本，不重复加入队列。',
'查看新版':'查看版本、大小和来源匹配情况。可重新检查或确认另存，保留原收藏。',
'导出库存':'生成本盘收藏清单，便于盘点。清单不包含模型权重。',
'查重复':'列出可能重复的文件供核对，不会自动删除。',
'制作迁盘清单':'在原盘生成用于迁移核对的清单。仍需自行复制模型文件。',
'核对迁盘':'对照迁盘清单检查复制结果，不移动或删除原盘文件。',
'刷新巡检':'重新检查本盘的容量、备份和校验待办，不做全盘文件校验。',
'保存巡检报告':'保存本次巡检结果，作为下次对比基准。可选择是否保存 Codex 建议。',
'7 天后提醒':'将选中待办推迟一周，保留待办记录。',
'恢复提醒':'取消所选待办的延后提醒。',
'请 Codex 分析这项':'将选中的待办填入分析页，先预览，确认后才发送。',
'预览并请求分析':'先查看准备交给本机 Codex 的内容。确认发送后可能联网并消耗额度。',
'复制分析请求':'复制分析请求到剪贴板，便于自行粘贴。不会自动发送。',
'选择 Codex 程序':'手动指定可信的本机 codex.exe，适合自动检测失败时使用。',
'本次附上已保存的维护约定（可在维护偏好填写）':'勾选后，本次分析请求会包含维护约定。请先检查是否含私人信息。',
'确认发送':'将预览中的内容交给本机 Codex 分析，可能联网并消耗额度。只返回建议。',
'查看存档':'读取选中的历史巡检报告，不重新执行分析。',
'保存偏好':'保存本盘的提醒间隔、分析偏好和维护约定。',
'登记今天已核实独立备份':'仅记录你已核实独立备份的日期。不会创建备份，请先自行确认。',
'停止':'请求停止当前离线保障任务，等待文件或连接释放。',
'补齐全盘缺项':'汇总本盘模型缺少的组件，去重后预览下载量。确认归档后才写入保障库。',
'预备通用环境':'准备可供多个模型复用的通用组件，先查看缺项和预计用量。',
'复核组件':'读取本地离线组件并核验文件完整性。不会重新下载模型。',
'使用说明':'查看离线保障的操作步骤、适用范围和限制。',
'补齐所选模型':'只准备选中模型缺少的组件，已有通用组件可复用。',
'生成恢复单':'生成该模型的文件引用和恢复说明。仍需保留原文件和保障库。',
'登记断网实测':'仅在已断网运行成功后填写，登记并锁定当前组件组合。按钮本身不会试跑。',
'解除版本锁':'清除该模型的实测标识并解除锁定，已有恢复单保留。',
'准备下载 / 更新':'查询所选组件的发布文件并预估用量。解析 Python 依赖时可能使用网络和临时空间。',
'导入文件':'选择本地可信组件文件，填写版本并预览，确认后归档。',
'导入目录':'按整套组件导入所选目录，确认前请核对目录内容及容量。',
'发布页':'在浏览器打开所选组件的发布页面。',
'生成组件恢复单':'为所选共享组件生成恢复资料，仍需保存原始组件文件。',
'设为默认版本':'切换此组件的默认版本，保留已锁定的实测环境。',
'恢复此版本':'为所选历史版本生成恢复单，需运行 Restore.cmd 才会还原。不更改默认版本。',
'联网检查':'查询离线组件的公开发布版本，不自动安装或替换。',
'读取查新报告':'读取已有报告中的离线组件更新信息，不发起新检查。',
'确认归档':'核对清单后下载或导入组件并设为默认版本。保留历史版本，可能增加占用。',
'取消检查':'请求停止本次检查或分析，不会停用每周计划。',
'立即检查':'联网比对仓库、文件和容量，生成本地基础报告。不调用 Codex，不自动下载。',
'立即核对权重和魔搭':'联网查询跟踪模型的真实文件、分片和镜像匹配情况。无需 Codex，不下载权重。',
'刷新记录':'重新读取本地跟踪记录，不联网查询。',
'标为已读':'清除跟踪提醒的未读标记，保留记录。',
'打开文件页':'在浏览器打开所选模型的仓库文件列表。',
'查看或收藏所选':'未下载的 35–39 项回到主列表，其他版本需确认后另存。',
'确认收藏所选':'核对所选权重的版本、文件和容量，确认后再下载。',
'Codex 分析':'确认后复用基础报告的候选数据，调用一次本机 Codex。可能消耗额度，不重新搜索仓库。',
'复制摘要':'复制公开仓库名、版本、体积和变化类型。请检查后再分享，不会自动发送。',
'每周附加 Codex 分析':'默认关闭。勾选后重新启用计划，每周查新后调用 Codex 分析，可能消耗额度。手动检查仍只生成基础报告。',
'Codex 自检':'检查本机 Codex 的路径、启动和登录状态，帮助排查分析失败。',
'刷新报告':'重读本地查新报告列表，并显示最近一份报告。',
'覆盖范围':'查看这次查新的覆盖情况、遗漏和查询异常。',
'确认下载所选版本':'确认容量后另存所选版本。保留旧版，不会自动清理。',
'查看发布页':'在浏览器中查看选中候选的发布信息。',
'忽略／恢复此提交':'切换对该版本的忽略状态，保留本地文件。',
'刷新本盘':'重新读取当前盘的版本和占用情况，更新保留建议。',
'设为主力':'将所选版本标记为主力，重新计算 14 天观察期。其他版本保留。',
'启用／更新每周检查':'按本机时间每周查新。默认无需 Codex，附加分析须勾选并确认。只出报告，不自动下载。',
'停用计划':'停用本机每周查新，保留历史报告。进行中的任务可能仍会完成。',
'恢复自动检测':'取消手动指定的 Codex 路径，重新自动检测并自检。',
'附带维护约定（默认关闭）':'开启后，查新分析可发送保存的维护约定，请先排除敏感信息。',
'发现未限制版候选（七个系列）':'扩展社区模型的候选搜索范围。发现候选后仍需核对权重和版本。',
'检查离线组件更新（GitHub、PyPI）':'将离线依赖的新版本纳入查新范围，不自动下载或安装。',
}
HINTS['打开所选仓库']='在浏览器打开选中的 Hugging Face 仓库，不会启动下载。'
HINTS['移出队列']=HINTS['移出']
HINTS['暂停下载']=HINTS['暂停队列']

WHY={
'选择保存位置':'队列还有任务。请先完成或移出队列，再切换目录。',
'队列已满':'请等一项完成，或移出一项再添加。',
'进行中':'该任务正在执行，不能重复启动。',
'自检中':'校验期间请等待读盘结束，或暂停队列。',
'暂停下载':'当前没有正在执行的任务。',
'暂停队列':'队列已暂停或正在停止。',
'取消下载':'仅在下载进行时可取消。已暂停的任务请在对应行点“取消”。',
'停止':'当前没有正在运行的保障任务。',
'取消检查':'当前没有运行中的检查。',
'取消任务':'当前没有运行中的任务。',
'确认归档':'请先准备或导入组件，等待生成可归档的清单。',
'7 天后提醒':'请选择一条可以延后的非紧急待办。',
'打开模型目录':'请先选中一个已下载的项目。',
'旧版文件默认保留':'尚未完成复核，或没有需要手动确认的旧文件。',
'取消并永久清理':'请等待复核结束。没有可安全清理的文件时不能执行。',
'返回并暂停':'已进入清理阶段，请等待操作结束。',
}
def meaning(label):
    s=label.strip()
    if s.endswith(' 主页'):return '在浏览器打开 '+s[:-3]+' 的 Hugging Face 发布主页。'
    if s.startswith('下载 ') and s.endswith(' 件'):
        return '只保存清单指定的 '+s[3:]+'，可在详情中核对。'+DOWNLOAD
    if s.startswith(('我确认这 ','无旧版待确认')):return HINTS['旧版文件默认保留']
    if s.startswith('查新报告 '):return REVIEW
    if s.startswith('魔搭候选 '):return HINTS['魔搭候选']
    return HINTS.get(s.split(' · ')[0],'')

def note(widget,description=None,disabled=None):
    if description is not None:widget._archive_tip=description
    if disabled is not None:widget._archive_reason=disabled
    return widget

def value(v):
    return v() if callable(v) else v

def explain(widget):
    data=vars(widget)
    override=data.get('_archive_tip')
    kind=widget.winfo_class()
    if override is None and kind not in ('Button','TButton','Checkbutton','TCheckbutton','Label','TLabel'):return ''
    name='' if kind in ('TCombobox','TEntry','Entry') else str(widget.cget('text') or '')
    if kind in ('Label','TLabel') and not override:
        if name=='自动选源 · 魔搭优先':return ROUTE
        if name=='磁盘预留 GB':return RESERVE
        if name.startswith(('队列为空','队列 ')):return '数字包含当前任务。最多 10 项，逐项下载并校验。正常退出后保留队列。'
        return ''
    message=value(override) or meaning(name)
    if not message:return ''
    from software_update import CHANNEL
    if CHANNEL=='Domestic':
        message=message.replace(DOWNLOAD,'完成后自动校验。优先魔搭，缺项按可信清单尝试第三方 HF-Mirror。').replace('可能使用 HF 流量','缺项可能由第三方 HF-Mirror 提供').replace('可能使用代理流量。下载后','使用直连。下载后')
    if kind not in ('Label','TLabel') and str(widget.cget('state'))=='disabled':
        why=value(data.get('_archive_reason')) or WHY.get(name) or '请等待当前任务结束后再试。'
        return message+'\n暂不可用　'+why
    return message

def bounds(w,x,y):
    # Use the work area of the monitor under the pointer, including negative offsets.
    if os.name=='nt':
        try:
            import ctypes as c
            from ctypes import wintypes as t
            class MonitorInfo(c.Structure):
                _fields_=[('size',t.DWORD),('monitor',t.RECT),('work',t.RECT),('flags',t.DWORD)]
            user=c.WinDLL('user32')
            locate=user.MonitorFromPoint
            locate.argtypes=[t.POINT,t.DWORD];locate.restype=t.HANDLE
            info=MonitorInfo();info.size=c.sizeof(info)
            if user.GetMonitorInfoW(t.HANDLE(locate(t.POINT(x,y),2)),c.byref(info)):
                r=info.work
                return r.left,r.top,r.right,r.bottom
        except (OSError,AttributeError,ValueError,TypeError):pass
    return 0,0,w.winfo_screenwidth(),w.winfo_screenheight()

def position(x,y,width,height,rect):
    left,top,right,bottom=rect
    px=max(left+5,min(x+14,right-width-5))
    py=y+22
    if py+height>bottom-5:py=y-height-14
    return px,max(top+5,py)

class Help:
    """One cancellable timer per Tk application, including modal children."""
    def __init__(self,root):
        self.root=root
        self.target=self.timer=self.popup=None
        self.serial=0
        for event,fn in [('<Enter>',self.enter),('<Leave>',self.leave),('<Destroy>',self.leave),
                         ('<Unmap>',self.leave),('<ButtonPress>',self.hide),('<KeyPress>',self.hide),
                         ('<MouseWheel>',self.hide)]:
            root.bind_all(event,fn,add='+')

    def leave(self,event):
        if self.target is not None and event.widget is self.target:self.hide()

    def hide(self,*_):
        self.serial+=1
        old,timer=self.popup,self.timer
        self.target=self.popup=self.timer=self.body=None
        if timer is not None:
            try:self.root.after_cancel(timer)
            except tk.TclError:pass
        if old is not None:
            try:old.destroy()
            except tk.TclError:pass

    def enter(self,event):
        self.hide()
        try:
            if not isinstance(event.widget,str) and explain(event.widget):
                self.target=event.widget
                self.schedule(450)
        except (tk.TclError,KeyError,AttributeError,TypeError):self.hide()

    def schedule(self,delay):
        key=self.serial
        self.timer=self.root.after(delay,lambda:self.show(key))

    def show(self,key):
        if key!=self.serial or self.target is None:return
        self.timer=None
        w=self.target
        try:
            x,y=w.winfo_pointerxy()
            if not w.winfo_viewable() or w.winfo_containing(x,y) is not w:
                self.hide();return
            msg=explain(w)
            if not msg:self.hide();return
            if self.popup is None:
                top=self.popup=tk.Toplevel(w.winfo_toplevel(),takefocus=False)
                top.withdraw();top.overrideredirect(True)
                try:top.attributes('-topmost',True)
                except tk.TclError:pass
                self.body=tk.Label(top,takefocus=False,bg='#123e41',fg='white',justify='left',
                                   padx=12,pady=9,wraplength=min(360,w.winfo_screenwidth()-44))
                self.body.pack()
            top=self.popup
            if self.body.cget('text')==msg:
                self.schedule(300);return
            self.body.config(text=msg)
            top.update_idletasks()
            if self.serial!=key:return
            px,py=position(x,y,top.winfo_reqwidth(),top.winfo_reqheight(),bounds(w,x,y))
            top.geometry('+%d+%d'%(px,py))
            top.deiconify()
            self.schedule(300)
        except (tk.TclError,KeyError,AttributeError,TypeError):
            if self.serial==key:self.hide()
