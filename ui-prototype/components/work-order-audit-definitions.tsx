const rules = [
  {
    id: 'R01', name: '处理时长达到7天', scope: '安装成功',
    definition: '用归档时间减创建时间，连续时长达到168小时即命中，恰好168小时计入。归档早于创建时，列为数据质量异常。',
  },
  {
    id: 'R02', name: '同小区坐标差异', scope: '安装成功 · 排除宽带远程销户',
    definition: '按地市、区县、小区分组，在720小时内比较有效坐标，两单相距达到1,000米即超限。若存在唯一最大聚集组，组内任意两单间距均小于1,000米，且工单数超过窗口内有效工单的一半，只计组外偏离工单。其余情形计入所有参与超限配对的工单。',
    example: '例如，同一小区两处各有3单且两组之间均相距超过1,000米，6单全部命中。',
  },
  {
    id: 'R03', name: '同一装维员集中报钟', scope: '安装成功',
    definition: '同一地市、同一装维账号按报钟时间比较，连续60分钟内出现至少3个不同接入号码，计入窗口内涉及的工单。相隔恰好60分钟计入，同一号码只计作1个号码。',
  },
  {
    id: 'R04', name: '凌晨报钟', scope: '安装成功',
    definition: '按北京时间判断报钟时刻，00:00起至06:00前命中。00:00整计入，06:00整排除。',
  },
  {
    id: 'R05', name: '同一接入号码同类工单至少5单', scope: '安装成功，排除换机',
    definition: '按地市、接入号码、订单类型和产品类型分组，以归档时间计算连续720小时（含边界）。按工单流水号去重后达到5单，窗口内的工单均命中，月报只计当月归档的命中工单。',
  },
  {
    id: 'R06', name: '同址多个合格宽带号码', scope: '安装成功 · 有线宽带 · 排除宽带远程销户',
    definition: '排除所有以9开头的接入号码。同一地市、区县和具体地址在720小时内出现至少2个不同的合格接入号码，计入涉及的合格工单。',
  },
  {
    id: 'R07', name: '同坐标不同楼栋', scope: '安装成功 · 排除宽带远程销户',
    definition: '同一地市内，在720小时内经度与纬度各自的数值都完全相同，且涉及至少2个不同的实际楼栋，计入涉及的工单。按原坐标数值比较，同栋不同房间视为同一楼栋。无法从安装地址识别楼栋时，列为数据质量异常。',
  },
  {
    id: 'R08', name: '30天内同址安装至少5单', scope: '安装成功 · 有线宽带新装 · 排除千里眼',
    definition: 'PBOSS订单类型等于「有线宽带」，且PBOSS业务类型包含「新装」、不包含「千里眼」。同一地市、区县和具体地址在720小时内达到5张不同流水号的合格工单，计入整个命中窗口内涉及的合格工单。',
  },
  {
    id: 'R09', name: '施工时长过短', scope: '安装成功 · 有线宽带新装 · 排除千里眼',
    definition: 'PBOSS订单类型等于「有线宽带」，且PBOSS业务类型包含「新装」、不包含「千里眼」。用最后一次上门安装结束时间减报钟时间，时长在0至10分钟之间即命中，含0分钟和10分钟。结束时间早于报钟时间时，列为数据质量异常。',
  },
  {
    id: 'R10', name: '同一装维员施工时段交叉', scope: '安装成功 · 排除宽带远程销户',
    definition: '同一地市、同一装维账号，为不同接入账号在不同具体地址施工。施工区间从报钟时间到最后一次上门安装结束时间，两段有效区间有正时长重叠时，双方均命中。首尾相接时重叠时长为0。旧表无接入账号列时使用接入号码。',
  },
  {
    id: 'R11', name: '调度至少5次', scope: '安装成功或安装失败',
    definition: '调度次数为非负整数且达到5次即命中。缺失、负数或非整数列为数据质量异常。',
  },
];

const conventions = [
  {
    title: '换机工单剔除',
    description: 'PBOSS订单类型或PBOSS业务类型任一包含「换机」，该工单从全部11项稽核、关联工单和归档工单总数中剔除。',
  },
  {
    title: '学校地址豁免',
    description: '安装地址或人工干预标准地址任一识别为学校场所时，安装成功且纳入稽核范围的工单按流水号计一次豁免，跳过R03、R06、R08、R09、R10及关联匹配，仍计入归档总数。校名优先从标准地址提取，无法识别时记为「学校名称待核实」。「大学路」「学校对面」等路名或地标描述按实际地址判定。',
  },
  {
    title: '人员汇总与个人稽核',
    description: '按所选归档月和数据权限统计。人数按命中工单的装维工号去重。同一工号在多个区县出现时，各区县分别统计，地市去重人数只计一次。个人排行按不同命中工单数倒序，各规则分别计数。工号缺失的工单不计入人员汇总。',
  },
  {
    title: '历史表头兼容',
    description: '旧版装机表无独立的PBOSS业务类型列，使用「产品类型」识别有线宽带，使用「PBOSS订单类型」识别新装和千里眼。旧表的这两列任一包含「换机」均剔除。',
  },
  {
    title: '月份与历史窗口',
    description: '按北京时间的归档月份统计。R02、R05至R08使用归档时间的连续720小时窗口，R03使用报钟时间的连续60分钟窗口，均含边界。R10按实际施工区间比较。可跨工作表、文件和月份取关联工单，报表只计目标月归档的命中工单。',
  },
  {
    title: '地市与区县归集',
    description: '所有规则均在同一地市内判定，再按命中工单所属区县归集。已命中且区县缺失的工单归入「区县待核实」，纳入地市汇总。',
  },
  {
    title: '异常总计与占比',
    description: '每项规则按工单流水号去重，同一工单可分别计入多项指标。异常工单总计按命中任意一项规则的流水号去重。异常占比＝异常工单总计 ÷ 同一月份、同一统计范围的归档工单数。归档工单数为0时显示「—」。',
  },
  {
    title: '小区与地址识别',
    description: 'R02优先从标准小区地址提取小区名，缺少该字段时参考人工干预标准地址，仍无法识别时从安装地址提取。R06、R08、R10匹配到具体门牌或房间，优先用人工干预标准地址，缺失时用安装地址。地址不完整时，仅在两栏已有信息一致时补足。农村散户需有可核实的独立户址。',
  },
  {
    title: '数据质量与归档分母',
    description: '字段缺失、无效或无法可靠识别时，跳过受影响的规则，字段齐备的其他规则照常判定。可归属月份和地市的有效归档工单仍纳入分母。R02、R07分别统计可参与工单数和坐标缺失、无效的工单数，样表的「维度」按纬度读取。数据质量明细仅管理员可查看。',
  },
  {
    title: '多表合并与重复工单',
    description: '各工作表和文件的可用工单合并后统一稽核。同一流水号的相同记录只保留一份，关键字段冲突时保留来源，待核实后再纳入。流水号、归档时间或地市无效而无法归集的记录列入数据质量明细。',
  },
  {
    title: '命中依据与关联工单',
    description: '点击报表指标数值可查看命中原因、计算依据和源文件位置。关联记录依账号数据权限展示，接入号码、详细地址等敏感字段按权限脱敏。',
  },
  {
    title: '试算与正式统计',
    description: '正式统计需确认目标月归档工单和滚动窗口所需历史数据齐备。试算中的0表示已导入的数据未命中，数据覆盖以报表标记为准。',
  },
];

export function WorkOrderAuditDefinitions() {
  return <section aria-labelledby="audit-definitions-title" className="rounded-xl border border-slate-200 bg-white">
    <header className="border-b border-slate-200 px-5 py-4">
      <h2 id="audit-definitions-title" className="font-semibold text-slate-900">口径说明</h2>
      <p className="mt-1 text-sm text-slate-600">装维工单稽核规则</p>
    </header>

    <div className="px-5 py-5">
      <h3 className="text-sm font-semibold text-slate-900">统计与数据口径</h3>
      <dl className="mt-3 grid gap-3 lg:grid-cols-2">
        {conventions.map(({ title, description }) => <div key={title} className="rounded-lg bg-slate-50 px-4 py-3">
          <dt className="text-sm font-medium text-slate-900">{title}</dt>
          <dd className="mt-1 text-sm leading-relaxed text-slate-700">{description}</dd>
        </div>)}
      </dl>
    </div>

    <div className="border-t border-slate-200 px-5 py-5">
      <h3 className="text-sm font-semibold text-slate-900">11项异常判定规则</h3>
      <ol className="mt-3 divide-y divide-slate-100 rounded-lg border border-slate-200">
        {rules.map(({ id, name, scope, definition, example }) => <li key={id} className="grid gap-2 px-4 py-4 md:grid-cols-[minmax(12rem,1fr)_minmax(0,3fr)] md:gap-5">
          <div>
            <h4 className="flex items-baseline gap-2 text-sm font-semibold text-slate-900">
              <span className="font-mono text-blue-700">{id}</span>{name}
            </h4>
            <p className="mt-1 text-xs leading-relaxed text-slate-600">{scope}</p>
          </div>
          <div className="text-sm leading-relaxed text-slate-700">
            <p>{definition}</p>
            {example && <p className="mt-1 text-slate-600">{example}</p>}
          </div>
        </li>)}
      </ol>
    </div>
  </section>;
}
