import{r as e}from"./rolldown-runtime-hePW80VL.js";import{t}from"./jsx-runtime-NZYk81nU.js";var n=e(t()),r={title:`开发约定`,description:`仓库规则：破坏性重构、校验边界、注释、生成文件、测试与函数抽取。`,icon:`ScrollText`},i={contents:[{heading:void 0,content:"仓库根目录的 `AGENTS.md` 是权威规则，本页解释它对日常改动的含义。"},{heading:`允许破坏性改动`,content:`不需要向后兼容。不要为了保留现有行为而加兼容层或保留过时的接口。改就改彻底。`},{heading:`校验只在边界做一次`,content:`外部数据只在**入口边界**校验一次；内部代码接收已知类型的值，不再重复防御性检查。`},{heading:`校验只在边界做一次`,content:`只校验正确运行所必需的字段。配置文件和上游数据里出现未知字段时容忍它，不要因此拒绝本来可用的输入。`},{heading:`不为极不可能的情况加复杂度`,content:`不要为猜测中的、极不可能的竞态或安全边界情况增加复杂度。如果确实认为有必要，先说明可能出什么问题、概率多大、需要多少额外代码，得到批准后再做。不要悄悄扩大改动范围。`},{heading:`结构`,content:`**主函数只写正常流程。** 校验和实现细节放在它下面的小辅助函数里。`},{heading:`结构`,content:`**不要过早抽取函数。** 只用一次的函数不抽；除非它会被复用、封装了确实复杂的逻辑，或代表一个能清楚命名的概念。`},{heading:`结构`,content:"**`__init__.py` 只做模块入口**：重新导出属性，实现放在单独的文件里。"},{heading:`注释`,content:`只为**不明显的约束**和**反直觉的行为**写注释。不给自解释的代码加注释。`},{heading:`生成文件`,content:"不要手工编辑生成的文件。改源头，然后重新生成。例如前端的 `src/api/schema.d.ts` 由 OpenAPI schema 生成：改了后端路由或模型后运行 `python scripts/dev.py typegen`，再提交结果。"},{heading:`测试`,content:`**测试真实实现。** 不要在测试里重复业务逻辑。`},{heading:`测试`,content:`**尽量不用 mock。**`},{heading:`测试`,content:`沿用仓库已有的工作流，不引入仓库没有的工具或流程。`},{heading:`工具链`,content:`工具`},{heading:`工具链`,content:`配置`},{heading:`工具链`,content:`ruff`},{heading:`工具链`,content:"`pyproject.toml` 的 `[tool.ruff]`，行宽 180"},{heading:`工具链`,content:`ty`},{heading:`工具链`,content:"`[tool.ty.*]`"},{heading:`工具链`,content:`pytest`},{heading:`工具链`,content:"`[tool.pytest.ini_options]`"},{heading:`工具链`,content:"提交前运行 `python scripts/dev.py check`。"}],headings:[{id:`允许破坏性改动`,content:`允许破坏性改动`},{id:`校验只在边界做一次`,content:`校验只在边界做一次`},{id:`不为极不可能的情况加复杂度`,content:`不为极不可能的情况加复杂度`},{id:`结构`,content:`结构`},{id:`注释`,content:`注释`},{id:`生成文件`,content:`生成文件`},{id:`测试`,content:`测试`},{id:`工具链`,content:`工具链`}]},a=[{depth:2,url:`#允许破坏性改动`,title:(0,n.jsx)(n.Fragment,{children:`允许破坏性改动`})},{depth:2,url:`#校验只在边界做一次`,title:(0,n.jsx)(n.Fragment,{children:`校验只在边界做一次`})},{depth:2,url:`#不为极不可能的情况加复杂度`,title:(0,n.jsx)(n.Fragment,{children:`不为极不可能的情况加复杂度`})},{depth:2,url:`#结构`,title:(0,n.jsx)(n.Fragment,{children:`结构`})},{depth:2,url:`#注释`,title:(0,n.jsx)(n.Fragment,{children:`注释`})},{depth:2,url:`#生成文件`,title:(0,n.jsx)(n.Fragment,{children:`生成文件`})},{depth:2,url:`#测试`,title:(0,n.jsx)(n.Fragment,{children:`测试`})},{depth:2,url:`#工具链`,title:(0,n.jsx)(n.Fragment,{children:`工具链`})}];function o(e){let t={code:`code`,h2:`h2`,li:`li`,p:`p`,strong:`strong`,table:`table`,tbody:`tbody`,td:`td`,th:`th`,thead:`thead`,tr:`tr`,ul:`ul`,...e.components};return(0,n.jsxs)(n.Fragment,{children:[(0,n.jsxs)(t.p,{children:[`仓库根目录的 `,(0,n.jsx)(t.code,{children:`AGENTS.md`}),` 是权威规则，本页解释它对日常改动的含义。`]}),`
`,(0,n.jsx)(t.h2,{id:`允许破坏性改动`,children:`允许破坏性改动`}),`
`,(0,n.jsx)(t.p,{children:`不需要向后兼容。不要为了保留现有行为而加兼容层或保留过时的接口。改就改彻底。`}),`
`,(0,n.jsx)(t.h2,{id:`校验只在边界做一次`,children:`校验只在边界做一次`}),`
`,(0,n.jsxs)(t.ul,{children:[`
`,(0,n.jsxs)(t.li,{children:[`外部数据只在`,(0,n.jsx)(t.strong,{children:`入口边界`}),`校验一次；内部代码接收已知类型的值，不再重复防御性检查。`]}),`
`,(0,n.jsx)(t.li,{children:`只校验正确运行所必需的字段。配置文件和上游数据里出现未知字段时容忍它，不要因此拒绝本来可用的输入。`}),`
`]}),`
`,(0,n.jsx)(t.h2,{id:`不为极不可能的情况加复杂度`,children:`不为极不可能的情况加复杂度`}),`
`,(0,n.jsx)(t.p,{children:`不要为猜测中的、极不可能的竞态或安全边界情况增加复杂度。如果确实认为有必要，先说明可能出什么问题、概率多大、需要多少额外代码，得到批准后再做。不要悄悄扩大改动范围。`}),`
`,(0,n.jsx)(t.h2,{id:`结构`,children:`结构`}),`
`,(0,n.jsxs)(t.ul,{children:[`
`,(0,n.jsxs)(t.li,{children:[(0,n.jsx)(t.strong,{children:`主函数只写正常流程。`}),` 校验和实现细节放在它下面的小辅助函数里。`]}),`
`,(0,n.jsxs)(t.li,{children:[(0,n.jsx)(t.strong,{children:`不要过早抽取函数。`}),` 只用一次的函数不抽；除非它会被复用、封装了确实复杂的逻辑，或代表一个能清楚命名的概念。`]}),`
`,(0,n.jsxs)(t.li,{children:[(0,n.jsxs)(t.strong,{children:[(0,n.jsx)(t.code,{children:`__init__.py`}),` 只做模块入口`]}),`：重新导出属性，实现放在单独的文件里。`]}),`
`]}),`
`,(0,n.jsx)(t.h2,{id:`注释`,children:`注释`}),`
`,(0,n.jsxs)(t.p,{children:[`只为`,(0,n.jsx)(t.strong,{children:`不明显的约束`}),`和`,(0,n.jsx)(t.strong,{children:`反直觉的行为`}),`写注释。不给自解释的代码加注释。`]}),`
`,(0,n.jsx)(t.h2,{id:`生成文件`,children:`生成文件`}),`
`,(0,n.jsxs)(t.p,{children:[`不要手工编辑生成的文件。改源头，然后重新生成。例如前端的 `,(0,n.jsx)(t.code,{children:`src/api/schema.d.ts`}),` 由 OpenAPI schema 生成：改了后端路由或模型后运行 `,(0,n.jsx)(t.code,{children:`python scripts/dev.py typegen`}),`，再提交结果。`]}),`
`,(0,n.jsx)(t.h2,{id:`测试`,children:`测试`}),`
`,(0,n.jsxs)(t.ul,{children:[`
`,(0,n.jsxs)(t.li,{children:[(0,n.jsx)(t.strong,{children:`测试真实实现。`}),` 不要在测试里重复业务逻辑。`]}),`
`,(0,n.jsx)(t.li,{children:(0,n.jsx)(t.strong,{children:`尽量不用 mock。`})}),`
`,(0,n.jsx)(t.li,{children:`沿用仓库已有的工作流，不引入仓库没有的工具或流程。`}),`
`]}),`
`,(0,n.jsx)(t.h2,{id:`工具链`,children:`工具链`}),`
`,(0,n.jsxs)(t.table,{children:[(0,n.jsx)(t.thead,{children:(0,n.jsxs)(t.tr,{children:[(0,n.jsx)(t.th,{children:`工具`}),(0,n.jsx)(t.th,{children:`配置`})]})}),(0,n.jsxs)(t.tbody,{children:[(0,n.jsxs)(t.tr,{children:[(0,n.jsx)(t.td,{children:`ruff`}),(0,n.jsxs)(t.td,{children:[(0,n.jsx)(t.code,{children:`pyproject.toml`}),` 的 `,(0,n.jsx)(t.code,{children:`[tool.ruff]`}),`，行宽 180`]})]}),(0,n.jsxs)(t.tr,{children:[(0,n.jsx)(t.td,{children:`ty`}),(0,n.jsx)(t.td,{children:(0,n.jsx)(t.code,{children:`[tool.ty.*]`})})]}),(0,n.jsxs)(t.tr,{children:[(0,n.jsx)(t.td,{children:`pytest`}),(0,n.jsx)(t.td,{children:(0,n.jsx)(t.code,{children:`[tool.pytest.ini_options]`})})]})]})]}),`
`,(0,n.jsxs)(t.p,{children:[`提交前运行 `,(0,n.jsx)(t.code,{children:`python scripts/dev.py check`}),`。`]})]})}function s(e={}){let{wrapper:t}=e.components||{};return t?(0,n.jsx)(t,{...e,children:(0,n.jsx)(o,{...e})}):o(e)}export{s as default,r as frontmatter,i as structuredData,a as toc};