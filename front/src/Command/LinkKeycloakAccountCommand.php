<?php

namespace App\Command;

use App\Security\AccountType;
use App\Security\KeycloakRealms;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\Exception\UniqueConstraintViolationException;
use Symfony\Component\Console\Attribute\AsCommand;
use Symfony\Component\Console\Command\Command;
use Symfony\Component\Console\Input\InputArgument;
use Symfony\Component\Console\Input\InputInterface;
use Symfony\Component\Console\Input\InputOption;
use Symfony\Component\Console\Output\OutputInterface;

#[AsCommand(name: 'app:keycloak:link', description: 'Link a Keycloak user ID to a timetable account.')]
final class LinkKeycloakAccountCommand extends Command
{
    public function __construct(private readonly Connection $db, private readonly KeycloakRealms $realms)
    {
        parent::__construct();
    }

    protected function configure(): void
    {
        $this->addArgument('username', InputArgument::REQUIRED, 'Timetable username.')
            ->addArgument('subject', InputArgument::REQUIRED, 'Immutable user ID from Keycloak.')
            ->addOption('create-global-admin', null, InputOption::VALUE_NONE, 'Create a new global administrator profile.');
    }

    protected function execute(InputInterface $input, OutputInterface $output): int
    {
        $subject = $input->getArgument('subject');
        $username = trim($input->getArgument('username'));
        if ($username === '' || mb_strlen($username) > 100) {
            $output->writeln('<error>Enter a valid timetable username.</error>');

            return Command::INVALID;
        }
        $record = $this->db->fetchAssociative('SELECT role, school_id FROM users WHERE username = ?', [$username]);
        $type = $input->getOption('create-global-admin') ? AccountType::GlobalAdmin
            : ($record ? AccountType::fromRecord($record) : null);
        if ($type === null) {
            $output->writeln('<error>Account unavailable.</error>');

            return Command::FAILURE;
        }
        $issuer = $this->realms->accountIssuer($type);
        if ($issuer === '' || strlen($issuer) > 255 || !preg_match('/^[A-Za-z0-9._:-]{1,255}$/D', $subject)) {
            $output->writeln('<error>Configure the issuer and provide a valid Keycloak user ID.</error>');

            return Command::INVALID;
        }
        try {
            if ($input->getOption('create-global-admin')) {
                $this->db->transactional(function () use ($username, $issuer, $subject): void {
                    $this->db->executeQuery('SELECT pg_advisory_xact_lock(?)', [\App\Timetable\RecordCleanup::SCHEDULING_LOCK]);
                    if ($this->db->fetchOne('SELECT id FROM users WHERE LOWER(username) = LOWER(?)', [$username])) {
                        throw new \InvalidArgumentException('This username already exists. Link the existing account instead.');
                    }
                    $this->db->executeStatement(<<<'SQL'
                        INSERT INTO users (username, full_name, password_hash, role, is_active, created_at,
                                           updated_at, keycloak_issuer, keycloak_subject)
                        VALUES (?, '', '!', 'ADMIN', true, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, ?, ?)
                        SQL, [$username, $issuer, $subject]);
                });
                $output->writeln('Global administrator profile created and linked.');

                return Command::SUCCESS;
            }
            $changed = $this->db->executeStatement(<<<'SQL'
                UPDATE users SET keycloak_issuer = ?, keycloak_subject = ?, updated_at = CURRENT_TIMESTAMP
                WHERE username = ? AND is_active
                  AND (keycloak_subject IS NULL OR (keycloak_issuer = ? AND keycloak_subject = ?))
                SQL, [$issuer, $subject, $username, $issuer, $subject]);
        } catch (\InvalidArgumentException $error) {
            $output->writeln('<error>'.$error->getMessage().'</error>');

            return Command::FAILURE;
        } catch (UniqueConstraintViolationException) {
            $changed = 0;
        }
        if ($changed !== 1) {
            $output->writeln('<error>Account unavailable or this identity is already linked to another account.</error>');
            return Command::FAILURE;
        }
        $output->writeln('Keycloak identity linked.');

        return Command::SUCCESS;
    }
}
