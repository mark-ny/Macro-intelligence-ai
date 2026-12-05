"use client";
import NativeChart from "./NativeChart";
import type {Props} from "./NativeChart";
export type {FormingBar} from "./NativeChart";
export function PriceChart(props:Props){return <NativeChart key={props.data.asset+"|"+(props.frame??"daily")} {...props}/>}
