import TruckDetails from './TruckDetails';

interface TruckPageProps {
  params: Promise<{ id: string }>;
}

export default async function TruckPage({ params }: TruckPageProps) {
  const { id } = await params;

  return <TruckDetails truckId={id} />;
}
