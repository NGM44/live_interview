import { HostRoom } from "@/components/host-room";

export default async function HostPage({ params }: { params: Promise<{ key: string }> }) {
  return <HostRoom hostKey={(await params).key} />;
}
