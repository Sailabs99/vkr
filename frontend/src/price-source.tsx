import type { Data } from "./main";

export function PriceSource({ data }: { data: Data }) {
  const { url, origin, period } = data.metadata.sources.price;
  return <><a href={url} target="_blank" rel="noreferrer">{origin}</a> · <time dateTime={period}>
    {period.split("-").reverse().join(".")}
  </time></>;
}
