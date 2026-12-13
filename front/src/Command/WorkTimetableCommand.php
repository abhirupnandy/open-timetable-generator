<?php

namespace App\Command;

use App\Timetable\RunQueue;
use Symfony\Component\Console\Attribute\AsCommand;
use Symfony\Component\Console\Command\Command;
use Symfony\Component\Console\Input\InputInterface;
use Symfony\Component\Console\Input\InputOption;
use Symfony\Component\Console\Output\OutputInterface;

#[AsCommand(name: 'app:timetable:work', description: 'Supervise queued Symfony timetable jobs.')]
final class WorkTimetableCommand extends Command
{
    public function __construct(private readonly RunQueue $queue)
    {
        parent::__construct();
    }

    protected function configure(): void
    {
        $this->addOption('once', null, InputOption::VALUE_NONE, 'Process at most one job and exit.');
    }

    protected function execute(InputInterface $input, OutputInterface $output): int
    {
        do {
            $id = $this->queue->workOne();
            if ($id !== null) {
                $output->writeln('Processed timetable run '.$id);
            }
            if ($input->getOption('once')) {
                break;
            }
            if ($id === null) {
                sleep(1);
            }
        } while (true);

        return Command::SUCCESS;
    }
}
