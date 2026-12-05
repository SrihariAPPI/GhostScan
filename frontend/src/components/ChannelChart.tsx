import React from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { WifiObservation } from "../types/ghostscan";

export const ChannelChart: React.FC<{ networks: WifiObservation[] }> = ({ networks }) => {
  if (networks.length === 0) {
    return null;
  }

  const channelCounts = new Map<number, number>();
  for (const net of networks) {
    channelCounts.set(net.channel, (channelCounts.get(net.channel) ?? 0) + 1);
  }

  const data = Array.from(channelCounts.entries())
    .sort((a, b) => a[0] - b[0])
    .map(([channel, count]) => ({
      channel: `Ch ${channel}`,
      count,
    }));

  return (
    <div className="gs-panel p-4">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
          Observed Channel Distribution
        </h3>
        <span className="text-[11px] font-mono text-[#93A4B8]">
          {networks.length} APs across {data.length} channels
        </span>
      </div>
      <div className="h-44 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 4, right: 8, left: -20, bottom: 0 }}>
            <CartesianGrid stroke="#263344" strokeDasharray="3 3" vertical={false} />
            <XAxis
              dataKey="channel"
              tick={{ fill: "#93A4B8", fontSize: 11, fontFamily: "JetBrains Mono, monospace" }}
              axisLine={{ stroke: "#263344" }}
              tickLine={false}
            />
            <YAxis
              allowDecimals={false}
              tick={{ fill: "#93A4B8", fontSize: 11, fontFamily: "JetBrains Mono, monospace" }}
              axisLine={{ stroke: "#263344" }}
              tickLine={false}
            />
            <Tooltip
              cursor={{ fill: "#263344", opacity: 0.35 }}
              contentStyle={{
                backgroundColor: "#101722",
                border: "1px solid #263344",
                borderRadius: "4px",
                fontSize: "12px",
                color: "#E8EEF5",
              }}
            />
            <Bar dataKey="count" name="Access Points" fill="#3985FF" radius={[2, 2, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
};
