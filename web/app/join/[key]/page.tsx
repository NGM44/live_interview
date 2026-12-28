import { CandidateRoom } from "@/components/candidate-room";

export default async function JoinPage({ params }: { params: Promise<{ key: string }> }) {
  return <CandidateRoom joinKey={(await params).key} />;
}
