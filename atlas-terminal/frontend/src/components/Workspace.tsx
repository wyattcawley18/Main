import { Group, Panel as RPanel, Separator } from "react-resizable-panels";
import { useStore } from "../core/store";
import { Panel } from "./Panel";

function Cell({ i }: { i: number }) {
  return (
    <RPanel id={`p${i}`} minSize={8}>
      <Panel index={i} />
    </RPanel>
  );
}

function Column({ ids, k }: { ids: number[]; k: string }) {
  const sizes = useStore((s) => s.sizes[k]);
  const setSizes = useStore((s) => s.setSizes);
  if (ids.length === 1) return <Panel index={ids[0]} />;
  return (
    <Group
      orientation="vertical"
      className="ws-group"
      id={k}
      defaultLayout={sizes ? Object.fromEntries(ids.map((id, n) => [`p${id}`, sizes[n]])) : undefined}
      onLayoutChanged={(l) => setSizes(k, ids.map((id) => (l as Record<string, number>)[`p${id}`]))}
    >
      {ids.map((id, n) => [n > 0 && <Separator key={`s${id}`} className="sep" />, <Cell key={id} i={id} />])}
    </Group>
  );
}

const ARRANGEMENTS: Record<number, number[][]> = {
  1: [[0]],
  2: [[0], [1]],
  4: [[0, 2], [1, 3]],
  6: [[0, 3], [1, 4], [2, 5]],
};

export function Workspace() {
  const count = useStore((s) => s.count);
  const sizes = useStore((s) => s.sizes[`cols${count}`]);
  const setSizes = useStore((s) => s.setSizes);
  const cols = ARRANGEMENTS[count];
  const key = `cols${count}`;
  return (
    <div className="workspace">
      <Group
        key={key}
        id={key}
        orientation="horizontal"
        className="ws-group"
        defaultLayout={sizes ? Object.fromEntries(cols.map((_, n) => [`c${n}`, sizes[n]])) : undefined}
        onLayoutChanged={(l) => setSizes(key, cols.map((_, n) => (l as Record<string, number>)[`c${n}`]))}
      >
        {cols.map((ids, n) => [
          n > 0 && <Separator key={`s${n}`} className="sep" />,
          <RPanel key={`c${n}`} id={`c${n}`} minSize={10}>
            <Column ids={ids} k={`${key}-col${n}`} />
          </RPanel>,
        ])}
      </Group>
    </div>
  );
}
